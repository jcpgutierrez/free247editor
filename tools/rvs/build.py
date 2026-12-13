"""Build the downloadable RVS.html from page.html (the published page's source).

    python3 tools/rvs/build.py

page.html is written for the Artifact tool, which adds the doctype and <head> when it publishes.
RVS.html is the same page wrapped in its own document, so anyone can download it and open it
in a browser next to their Claude video editor (no account, no server; notes stay on that computer).
"""
from pathlib import Path

HERE = Path(__file__).parent
page = (HERE / "page.html").read_text(encoding="utf-8")
head = ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
        '<style>:root{padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}'
        'body{margin:0}[hidden]{display:none!important}</style>\n</head>\n<body>\n')
(HERE / "RVS.html").write_text(head + page + "\n</body>\n</html>\n", encoding="utf-8")
print("wrote", HERE / "RVS.html")
