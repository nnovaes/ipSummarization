import json
import ipaddress
import shutil
from pathlib import Path

from summarize_ip import summarize_simple, summarize_with_load


def _read_lines(path):
    with open(path, "r", encoding="ascii") as handle:
        return [line.strip() for line in handle if line.strip()]


def _expand_range_text(value):
    start, end = value.split("-", 1)
    start = start.strip()
    end = end.strip()
    if "." not in end:
        parts = start.split(".")
        end = ".".join(parts[:3] + [end])
    return start, end


def _expected_summarized_from_lines(lines):
    networks = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if "-" in line:
            start, end = _expand_range_text(line)
            networks.extend(
                ipaddress.summarize_address_range(
                    ipaddress.ip_address(start), ipaddress.ip_address(end)
                )
            )
        else:
            if "/" in line:
                networks.append(ipaddress.ip_network(line, strict=False))
            else:
                networks.append(ipaddress.ip_network(f"{line}/32", strict=False))
    collapsed = list(ipaddress.collapse_addresses(networks))
    collapsed.sort(key=lambda net: (int(net.network_address), net.prefixlen))
    return [net.with_prefixlen for net in collapsed]


def _examples_dir():
    repo_root = Path(__file__).resolve().parents[1]
    candidate = repo_root / "examples"
    if candidate.exists():
        return candidate
    cwd_candidate = Path.cwd() / "examples"
    if cwd_candidate.exists():
        return cwd_candidate
    data_candidate = Path("/summarize/data")
    if data_candidate.exists():
        return data_candidate
    raise FileNotFoundError("examples directory not found")


def test_simple_summarization(tmp_path):
    source = _examples_dir() / "sample_ip_list.txt"
    target = tmp_path / "sample_ip_list.txt"
    shutil.copy(source, target)

    stamp = "01-01-70_010203"
    result = summarize_simple(str(target), output_dir=str(tmp_path), timestamp=stamp)

    summarized = _read_lines(result["valid_path"])
    invalid = _read_lines(result["invalid_path"])

    expected = _expected_summarized_from_lines(_read_lines(target))
    assert summarized == expected
    assert invalid == []


def test_range_handling(tmp_path):
    content = [
        "103.120.66.0-103.120.66.155",
        "103.120.66.10-20",
    ]
    target = tmp_path / "range_input.txt"
    target.write_text("\n".join(content), encoding="ascii")

    stamp = "01-01-70_020304"
    result = summarize_simple(str(target), output_dir=str(tmp_path), timestamp=stamp)

    summarized = _read_lines(result["valid_path"])
    invalid = _read_lines(result["invalid_path"])

    expected = _expected_summarized_from_lines(content)
    assert summarized == expected
    assert invalid == []


def test_load_distribution_readme_outputs(tmp_path):
    source = _examples_dir() / "sample_ip_list_load.txt"
    target = tmp_path / "sample_ip_list_load.txt"
    shutil.copy(source, target)

    stamp = "01-01-70_030405"
    summarize_with_load(str(target), 4, output_dir=str(tmp_path), timestamp=stamp)

    expected_summarized = {
        "node_0": [
            "103.60.9.27/32",
            "103.60.9.75/32",
            "103.62.49.193/32",
            "103.62.49.195/32",
            "103.62.49.198/32",
            "103.62.49.203/32",
            "103.62.49.205/32",
            "103.62.49.208/32",
            "103.120.66.0/25",
            "103.120.66.128/28",
            "103.120.66.144/29",
            "103.120.66.152/30",
            "103.227.255.101/32",
            "104.62.0.0/18",
        ],
        "node_1": [
            "104.62.49.64/26",
            "104.62.49.128/25",
            "104.62.50.0/23",
            "104.62.64.0/18",
        ],
        "node_2": [
            "104.62.128.0/18",
            "104.62.192.0/19",
        ],
        "node_3": [
            "104.62.224.0/19",
        ],
    }

    for node_name, expected in expected_summarized.items():
        summarized_path = tmp_path / f"{stamp}.{node_name}.summarized.list"
        assert _read_lines(summarized_path) == expected

    addresses_path = tmp_path / f"{stamp}.node_0.addresses.list"
    first_line = _read_lines(addresses_path)[0]
    assert first_line == "address,load,hosts,weightedLoad"

    results_path = tmp_path / f"{stamp}.results.json"
    with open(results_path, "r", encoding="ascii") as handle:
        results = json.load(handle)
    results_map = {entry["nodeName"]: entry for entry in results}

    expected_results = {
        "node_0": {"load": 251.0, "weightedLoad": 33287},
        "node_1": {"load": 48.0, "weightedLoad": 34176},
        "node_2": {"load": 6.0, "weightedLoad": 49152},
        "node_3": {"load": 2.0, "weightedLoad": 16384},
    }
    for node_name, expected in expected_results.items():
        assert float(results_map[node_name]["load"]) == expected["load"]
        assert int(results_map[node_name]["weightedLoad"]) == expected["weightedLoad"]


def test_invalid_ip_written(tmp_path):
    source = _examples_dir() / "sample_ip_list_load.txt"
    target = tmp_path / "sample_ip_list_load.txt"
    shutil.copy(source, target)

    stamp = "01-01-70_040506"
    summarize_with_load(str(target), 4, output_dir=str(tmp_path), timestamp=stamp)

    invalid_path = tmp_path / f"{stamp}.invalid.list"
    invalid_lines = _read_lines(invalid_path)
    assert "@{address=300.8.8.8; load=4}" in invalid_lines


def test_cleanup_removes_list_files(tmp_path):
    (tmp_path / "old.list").write_text("old", encoding="ascii")
    (tmp_path / "keep.txt").write_text("keep", encoding="ascii")

    source = _examples_dir() / "sample_ip_list_load.txt"
    target = tmp_path / "sample_ip_list_load.txt"
    shutil.copy(source, target)

    stamp = "01-01-70_050607"
    summarize_with_load(
        str(target), 4, output_dir=str(tmp_path), timestamp=stamp, cleanup=True
    )

    assert not (tmp_path / "old.list").exists()
    assert (tmp_path / "keep.txt").exists()
    assert (tmp_path / f"{stamp}.node_0.summarized.list").exists()
