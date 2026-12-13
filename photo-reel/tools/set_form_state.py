#!/usr/bin/env python3
"""Open the PHOTO REEL contact form in a deploy bundle (the repository keeps it paused).

Usage: set_form_state.py open <site_dir>
Only used by the deploy workflow when the receiving address secret is set.
"""
import sys
from pathlib import Path

NOTICE = '<p class="pr-form__paused" role="status">お問い合わせ受付は準備中です。受付開始まで、いましばらくお待ちください。</p>\n'
REPLACEMENTS = [
    (NOTICE, ''),
    (' data-endpoint="/form/contact.php" data-paused novalidate>', ' data-endpoint="/form/contact.php" novalidate>'),
    ('<button type="submit" class="pr-form__submit" disabled aria-disabled="true">お問い合わせ受付は準備中です</button>',
     '<button type="submit" class="pr-form__submit">無料で見積りを依頼する</button>'),
]


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] != 'open':
        print(__doc__)
        return 2
    page = Path(sys.argv[2]) / 'index.html'
    html = page.read_text(encoding='utf-8')
    for old, new in REPLACEMENTS:
        if html.count(old) != 1:
            print(f'::error::Paused-form markup not found exactly once in {page}: {old[:60]!r}')
            return 1
        html = html.replace(old, new)
    page.write_text(html, encoding='utf-8')
    print('Contact form opened in the deploy bundle.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
