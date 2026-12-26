# Headless Chromium for the report's screenshots (just report-screenshots).
# The official image ships the browsers and their system libraries, not the Python package,
# which must match the browsers' version.
ARG PLAYWRIGHT_VERSION
FROM mcr.microsoft.com/playwright/python:v${PLAYWRIGHT_VERSION}-noble
ARG PLAYWRIGHT_VERSION
RUN pip install --no-cache-dir --break-system-packages "playwright==${PLAYWRIGHT_VERSION}"
