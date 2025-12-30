FROM python:3.11-slim

RUN mkdir -p /summarize/data

WORKDIR /summarize
COPY summarize_ip.py /summarize/summarize_ip.py
COPY requirements-dev.txt /summarize/requirements-dev.txt
COPY ./tests /summarize/tests
COPY ./examples/* /summarize/data

RUN python -m pip install --no-cache-dir -r requirements-dev.txt && \
    python -m pytest -q

ENTRYPOINT ["python", "/summarize/summarize_ip.py"]
