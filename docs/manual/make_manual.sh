#!/bin/sh
# Makes the PDF manual with Chrome, Chromium or Edge, given as the first argument.
cd "$(dirname "$0")" || exit 1
"${1:-google-chrome}" --headless --no-sandbox --disable-gpu --no-pdf-header-footer \
    --print-to-pdf=../BanglaOCRStudio_Manual_bn.pdf manual_bn.html
