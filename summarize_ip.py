#!/usr/bin/env python3
import argparse
import csv
import datetime as dt
import ipaddress
import json
import math
import os
import sys


def _timestamp(now=None):
    if now is None:
        now = dt.datetime.now()
    return now.strftime("%m-%d-%y_%I%M%S")


def _write_lines(path, lines):
    with open(path, "w", encoding="ascii") as handle:
        for index, line in enumerate(lines):
            if index:
                handle.write("\n")
            handle.write(str(line))


def _resolve_input_path(input_file, data_dir):
    if os.path.isabs(input_file) or os.path.exists(input_file):
        return os.path.abspath(input_file)
    candidate = os.path.join(data_dir, input_file)
    if os.path.exists(candidate):
        return os.path.abspath(candidate)
    raise FileNotFoundError(f"Input file not found: {input_file}")


def _parse_network(address):
    address = address.strip()
    if "/" in address:
        return ipaddress.ip_network(address, strict=False)
    return ipaddress.ip_network(f"{address}/32", strict=False)


def _expand_range_text(value):
    start, end = value.split("-", 1)
    start = start.strip()
    end = end.strip()
    if "." not in end:
        parts = start.split(".")
        if len(parts) != 4:
            raise ValueError(f"Invalid short range start: {start}")
        end = ".".join(parts[:3] + [end])
    return start, end


def parse_address_to_networks(value):
    value = value.strip()
    if "-" in value:
        start_str, end_str = _expand_range_text(value)
        start_ip = ipaddress.ip_address(start_str)
        end_ip = ipaddress.ip_address(end_str)
        if start_ip > end_ip:
            raise ValueError(f"Range start {start_ip} after end {end_ip}")
        return list(ipaddress.summarize_address_range(start_ip, end_ip))
    return [_parse_network(value)]


def _collapse_networks(networks):
    collapsed = list(ipaddress.collapse_addresses(networks))
    collapsed.sort(key=lambda net: (int(net.network_address), net.prefixlen))
    return [net.with_prefixlen for net in collapsed]


def _number_of_hosts(network):
    if network.version != 4:
        raise ValueError("Only IPv4 is supported.")
    if network.prefixlen == 32:
        return 1
    if network.prefixlen == 31:
        return 0
    return network.num_addresses - 2


def _split_subnet_evenly(cidr, nodes, load):
    network = ipaddress.ip_network(cidr, strict=False)
    current_mask = network.prefixlen
    total_hosts = _number_of_hosts(network)
    hosts_per_node = total_hosts // nodes if nodes else 0
    new_mask = current_mask

    for mask in range(current_mask, 33):
        test_net = ipaddress.ip_network(f"{network.network_address}/{mask}")
        if _number_of_hosts(test_net) + 2 < hosts_per_node:
            new_mask = mask
            break

    if new_mask == current_mask:
        new_subnets = [network]
    else:
        new_subnets = list(network.subnets(new_prefix=new_mask))

    new_load = int(math.ceil(load / len(new_subnets))) if new_subnets else load
    results = []
    for subnet in new_subnets:
        results.append(
            {
                "address": subnet.with_prefixlen,
                "load": new_load,
                "hosts": subnet.num_addresses,
                "sort": int(subnet.network_address),
            }
        )
    return results


def _find_index(weighted_loads, limit, current_load):
    result = 0
    for index, load in enumerate(weighted_loads):
        if current_load + load <= limit:
            result = index
            break
        if index == len(weighted_loads) - 1:
            result = index
            break
    return result


def _split_nodes(addresses, nodes):
    local_list = list(addresses)
    total_weighted = sum(item["weightedLoad"] for item in local_list)
    load_per_node = int(math.ceil(total_weighted / nodes)) if nodes else 0

    node_list = []
    for node_index in range(nodes):
        node = {
            "nodeName": f"node_{node_index}",
            "load": 0.0,
            "weightedLoad": 0,
            "addresses": [],
        }
        while node["weightedLoad"] <= load_per_node and local_list:
            if node["weightedLoad"] + local_list[0]["load"] < load_per_node:
                item = local_list.pop(0)
            else:
                index = _find_index(
                    [entry["weightedLoad"] for entry in local_list],
                    load_per_node,
                    node["weightedLoad"],
                )
                item = local_list.pop(index)
            node["addresses"].append(item)
            node["weightedLoad"] += item["weightedLoad"]
            node["load"] += item["load"]
        node_list.append(node)

    for node in node_list:
        plain = [item["address"] for item in node["addresses"]]
        summarized = _collapse_networks([_parse_network(addr) for addr in plain])
        node["plain_addresses_list"] = plain
        node["summarized_list"] = summarized
        node["plain_addresses"] = plain[0] if len(plain) == 1 else plain
        node["summarized"] = summarized[0] if len(summarized) == 1 else summarized
    return node_list


def summarize_simple(input_path, output_dir=None, timestamp=None):
    if output_dir is None:
        output_dir = os.path.dirname(input_path) or "."
    if timestamp is None:
        timestamp = _timestamp()

    valid_networks = []
    invalid_lines = []
    with open(input_path, "r", encoding="ascii") as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            try:
                valid_networks.extend(parse_address_to_networks(line))
            except ValueError:
                invalid_lines.append(line)

    summarized = _collapse_networks(valid_networks)
    base_name = os.path.splitext(os.path.basename(input_path))[0]
    valid_path = os.path.join(
        output_dir, f"{base_name}_summarized_{timestamp}.list"
    )
    invalid_path = os.path.join(
        output_dir, f"{base_name}_invalid_{timestamp}.list"
    )

    _write_lines(valid_path, summarized)
    _write_lines(invalid_path, invalid_lines)
    return {"valid_path": valid_path, "invalid_path": invalid_path}


def summarize_with_load(
    input_path, nodes, output_dir=None, timestamp=None, cleanup=False
):
    if output_dir is None:
        output_dir = os.path.dirname(input_path) or "."
    if timestamp is None:
        timestamp = _timestamp()
    os.makedirs(output_dir, exist_ok=True)

    if cleanup:
        for filename in os.listdir(output_dir):
            if filename.endswith(".list"):
                os.remove(os.path.join(output_dir, filename))

    with open(input_path, "r", encoding="ascii", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)

    input_list = []
    invalid_rows = []
    for row in rows:
        address = (row.get("address") or "").strip()
        load_value = (row.get("load") or "").strip()
        if not address or not load_value:
            invalid_rows.append({"address": address, "load": load_value})
            continue
        try:
            load = int(float(load_value))
        except ValueError:
            invalid_rows.append({"address": address, "load": load_value})
            continue

        try:
            if "-" in address:
                converted = parse_address_to_networks(address)
                if converted:
                    base_load = int(load / len(converted))
                    remainder = int(load - (base_load * len(converted)))
                else:
                    base_load = load
                    remainder = 0
                for index, item in enumerate(converted):
                    extra = 1 if index >= len(converted) - remainder else 0
                    item_load = base_load + extra
                    input_list.append(
                        {
                            "address": item.with_prefixlen,
                            "load": item_load,
                            "hosts": item.num_addresses,
                            "sort": int(item.network_address),
                        }
                    )
            else:
                network = _parse_network(address)
                input_list.append(
                    {
                        "address": network.with_prefixlen,
                        "load": load,
                        "hosts": network.num_addresses,
                        "sort": int(network.network_address),
                    }
                )
        except ValueError:
            invalid_rows.append({"address": address, "load": load_value})

    input_list.sort(key=lambda item: item["sort"])

    split_list = []
    for entry in input_list:
        split_list.extend(
            _split_subnet_evenly(entry["address"], nodes, entry["load"])
        )

    split_list.sort(key=lambda item: item["sort"])
    for entry in split_list:
        entry["weightedLoad"] = int(entry["load"] * entry["hosts"])

    dedup_map = {}
    dedup_list = []
    for entry in split_list:
        address = entry["address"]
        if address not in dedup_map:
            dedup_map[address] = entry
            dedup_list.append(entry)
        else:
            existing = dedup_map[address]
            existing["load"] += entry["load"]
            existing["weightedLoad"] += entry["weightedLoad"]

    dedup_list.sort(key=lambda item: item["sort"])

    node_list = _split_nodes(dedup_list, nodes)

    original_path = os.path.join(output_dir, f"{timestamp}.original.list")
    original_lines = ["address,load"]
    for row in rows:
        original_lines.append(f"{row.get('address')},{row.get('load')}")
    _write_lines(original_path, original_lines)

    results_path = os.path.join(output_dir, f"{timestamp}.results.json")
    results_payload = [
        {
            "nodeName": node["nodeName"],
            "load": float(node["load"]),
            "weightedLoad": int(node["weightedLoad"]),
        }
        for node in node_list
    ]
    with open(results_path, "w", encoding="ascii") as handle:
        json.dump(results_payload, handle, indent=2)

    json_path = os.path.join(output_dir, f"{timestamp}.json")
    json_payload = []
    for node in node_list:
        json_payload.append(
            {
                "load": float(node["load"]),
                "addresses": node["addresses"],
                "weightedLoad": int(node["weightedLoad"]),
                "nodeName": node["nodeName"],
                "plain_addresses": node["plain_addresses"],
                "summarized": node["summarized"],
            }
        )
    with open(json_path, "w", encoding="ascii") as handle:
        json.dump(json_payload, handle, indent=2)

    for node in node_list:
        base = os.path.join(output_dir, f"{timestamp}.{node['nodeName']}")
        addresses_path = f"{base}.addresses.list"
        address_lines = ["address,load,hosts,weightedLoad"]
        for entry in node["addresses"]:
            address_lines.append(
                f"{entry['address']},{entry['load']},{entry['hosts']},{entry['weightedLoad']}"
            )
        _write_lines(addresses_path, address_lines)

    for node in node_list:
        base = os.path.join(output_dir, f"{timestamp}.{node['nodeName']}")
        summarized_path = f"{base}.summarized.list"
        _write_lines(summarized_path, node["summarized_list"])

    invalid_path = os.path.join(output_dir, f"{timestamp}.invalid.list")
    invalid_lines = [
        f"@{{address={row['address']}; load={row['load']}}}"
        for row in invalid_rows
    ]
    _write_lines(invalid_path, invalid_lines)

    return {
        "output_dir": output_dir,
        "timestamp": timestamp,
        "nodes": node_list,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Summarize IP lists.")
    parser.add_argument("input_file")
    parser.add_argument("node_count", nargs="?", type=int)
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--data-dir", default="./data")
    parser.add_argument("--timestamp")
    args = parser.parse_args(argv)

    try:
        input_path = _resolve_input_path(args.input_file, args.data_dir)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    output_dir = os.path.dirname(input_path) or "."
    timestamp = args.timestamp

    if args.node_count is None:
        summarize_simple(input_path, output_dir=output_dir, timestamp=timestamp)
        return 0

    if args.node_count <= 0:
        print("number of nodes can't be zero", file=sys.stderr)
        return 1

    summarize_with_load(
        input_path,
        args.node_count,
        output_dir=output_dir,
        timestamp=timestamp,
        cleanup=args.cleanup,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
