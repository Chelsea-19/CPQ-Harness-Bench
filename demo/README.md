# CPQ-Harness-Bench Interactive Demo

Run locally without any API key:

```sh
streamlit run demo/app.py
```

Build container:

```sh
docker build -f demo/Dockerfile -t cpq-harness-bench-demo:v2.0 .
docker run -p 8080:8080 cpq-harness-bench-demo:v2.0
```
