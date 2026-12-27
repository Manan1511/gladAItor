FROM python:3.11-slim-bookworm
WORKDIR /submission
# The engine, the starter kit (so kit-based and house bots run here exactly as on a
# laptop) and the worker. All three are pure Python with no third-party dependencies.
COPY engine/src/gladaitor_engine/ /usr/local/lib/python3.11/site-packages/gladaitor_engine/
COPY kit/src/gladaitor_kit/ /usr/local/lib/python3.11/site-packages/gladaitor_kit/
COPY runner/src/gladaitor_runner/ /usr/local/lib/python3.11/site-packages/gladaitor_runner/
USER 65532:65532
ENTRYPOINT ["python", "-I", "-B", "-u", "-m", "gladaitor_runner.worker", "--bot", "/submission"]
