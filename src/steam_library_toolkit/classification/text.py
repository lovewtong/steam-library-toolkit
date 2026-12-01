"""Render external text literally in Markdown without changing stored values."""
from html import escape
import re


def markdown_text(value):
    text = str(value).replace('\r', ' ').replace('\n', ' ')
    text = escape(text, quote=True).replace('|', '&#124;')
    text = re.sub(r'([\\`*{}\[\]()#!~])', r'\\\1', text)
    # CommonMark leaves underscores inside words literal; keep identifiers such
    # as license_file readable, but quote complete emphasis-marker runs.
    text = re.sub(r'_+', lambda match: match.group() if
                  (match.start() and match.end() < len(text)
                   and text[match.start() - 1].isalnum() and text[match.end()].isalnum())
                  else '\\_' * len(match.group()), text)
    # A date or a hyphenated title is plain text. Escape list markers only at
    # the beginning, where a Markdown parser could turn them into structure.
    text = re.sub(r'^(\s*)([-+])(?=\s)', r'\1\\\2', text)
    return re.sub(r'^(\s*\d+)\.(?=\s)', r'\1\\.', text)
