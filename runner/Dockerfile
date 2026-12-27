FROM python:3.11-slim-bookworm
WORKDIR /submission
COPY engine/src/gladaitor_engine/ /usr/local/lib/python3.11/site-packages/gladaitor_engine/
COPY runner/src/gladaitor_runner/ /usr/local/lib/python3.11/site-packages/gladaitor_runner/
USER 65532:65532
ENTRYPOINT ["python", "-I", "-B", "-u", "-m", "gladaitor_runner.worker", "--bot", "/submission"]
