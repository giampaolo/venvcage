"""Sphinx configuration file.

Sphinx doc:
https://www.sphinx-doc.org/en/master/usage/configuration.html
"""

import pathlib
import re
import time

_HERE = pathlib.Path(__file__).resolve().parent
_ROOT_DIR = _HERE.parent

_SOURCE = (_ROOT_DIR / "venvcage" / "__init__.py").read_text()

PROJECT_NAME = "venvcage"
AUTHOR = "Giampaolo Rodola"
THIS_YEAR = time.strftime("%Y")
VERSION = re.search(r'^__version__ = "(.+)"$', _SOURCE, re.MULTILINE).group(1)
GITHUB_URL = "https://github.com/giampaolo/venvcage"

# =====================================================================
# Core
# =====================================================================

needs_sphinx = "9.1"
language = "en"
nitpicky = True  # always warn on unresolved cross-references

# =====================================================================
# Extensions
# =====================================================================

extensions = [
    "sphinx.ext.extlinks",
    "sphinx_copybutton",
]

# Don't copy the prompt and the output.
copybutton_exclude = ".linenos, .gp, .go"

extlinks = {
    "gh": (GITHUB_URL + "/issues/%s", "#%s"),
}

# =====================================================================
# Project metadata
# =====================================================================

project = PROJECT_NAME
author = AUTHOR
version = release = VERSION
copyright = f"{THIS_YEAR} {AUTHOR}"  # shown in the footer

# =====================================================================
# Paths and exclusions
# =====================================================================

exclude_patterns = ["_build"]

# =====================================================================
# HTML
# =====================================================================

html_theme = "pydata_sphinx_theme"
html_title = PROJECT_NAME
templates_path = ["_templates"]
html_static_path = ["_static"]
html_css_files = ["css/custom.css"]
html_favicon = "_static/favicon.svg"
html_show_sourcelink = False
html_show_sphinx = False
# Every page is top-level: the theme's own sidebar would be empty.
html_sidebars = {"**": ["sidebar-pages"]}
html_theme_options = {
    "logo": {
        "text": PROJECT_NAME,
        "image_light": "_static/logo.svg",
        "image_dark": "_static/logo-dark.svg",
    },
    "github_url": GITHUB_URL,
    "navbar_center": [],
    "article_header_start": [],
    "secondary_sidebar_items": ["page-toc"],
    "footer_start": ["copyright"],
    "footer_end": [],
    "show_prev_next": True,
    "navigation_with_keys": False,
}
