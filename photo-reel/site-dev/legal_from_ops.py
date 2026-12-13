"""受注・業務部の ops/legal/*.md から、サイトの規約ページ本文(site-dev/pages/*.html)を作る。
【空欄…】【公開日】は「準備中」、【要決定…】の注記は外す、【値】は値だけ残す。"""
import re, sys, html
OPS, PAGES = sys.argv[1], sys.argv[2]
JOBS = [("tokushoho", "10-tokushoho.html", "/legal/tokushoho/", "特定商取引法に基づく表記", "PHOTO REEL（ショート動画制作サービス）の特定商取引法に基づく表記です。"),
        ("privacy", "20-privacy.html", "/legal/privacy/", "プライバシーポリシー", "PHOTO REEL（ショート動画制作サービス）のプライバシーポリシーです。"),
        ("terms", "30-terms.html", "/legal/terms/", "利用規約", "PHOTO REEL（ショート動画制作サービス）の利用規約です。")]
SPECIAL = {"動画・画像の生成・編集：【要決定：実際に使うサービス名を記載（例：CapCut、Kling AI、Higgsfield 等）】": "動画・画像の生成・編集：動画生成・画像編集サービス（AIサービスを含む）"}
def fill(t):
    t = SPECIAL.get(t.strip(), t)
    t = re.sub(r"【販売事業者名】", "PHOTO REEL運営者", t)
    t = re.sub(r"【(空欄|公開日)[^】]*】", "準備中", t)
    t = re.sub(r"【要決定[^】]*】", "", t)
    t = re.sub(r"【([^】]*)】", r"\1", t)
    t = t.strip()
    return t or "準備中"
def inline(t):
    return html.escape(fill(t), quote=False)
def cell(t):
    v = inline(t)
    return "準備中" if v.startswith("準備中") else v
def convert(md, name):
    out, lst, skip = [], None, False
    def close():
        nonlocal lst
        if lst: out.append(f"    </{lst}>"); lst = None
    for raw in md.splitlines():
        line = raw.rstrip()
        if name == "privacy" and line.startswith("## "):
            skip = line.startswith("## 6.")
            if skip:
                close(); out.append("    <h2>6. Cookie・アクセス解析</h2>")
                out.append("    <p>本サイトでは、アクセス解析ツールは使用していません。お問い合わせフォームでは、不正な送信を防ぐためにCookie等を使用する場合があります。</p>")
                continue
        if skip: continue
        if not line or line.startswith(">") or line.startswith("|---"):
            if not line: close()
            continue
        if line.startswith("# "):
            close(); out.append(f"    <h1>{html.escape(re.sub(r'（下書き）', '', line[2:]).strip())}</h1>"); continue
        if line.startswith("## "):
            close(); out.append(f"    <h2>{inline(line[3:])}</h2>"); continue
        if line.startswith("| "):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if cells[0] == "項目": close(); out.append('    <table class="law-table"><tbody>'); lst = "tbody_"; continue
            out.append(f"      <tr><th scope=\"row\">{inline(cells[0])}</th><td>{cell(cells[1])}</td></tr>"); continue
        m = re.match(r"(\d+)\. (.*)", line.strip()) if not line.startswith("   ") else None
        b = re.match(r"- (.*)", line)
        if m or b:
            kind = "ol" if m else "ul"
            if lst != kind: close(); out.append(f"    <{kind}>"); lst = kind
            out.append(f"      <li>{inline((m or b).group(2 if m else 1))}</li>"); continue
        if line.startswith("   ") and lst in ("ol", "ul"):
            out[-1] = out[-1][:-5] + "<br>" + inline(line.strip()) + "</li>"; continue
        close(); out.append(f"    <p>{inline(line)}</p>")
    close()
    return "\n".join(o.replace("    </tbody_>", "    </tbody></table>") for o in out)
for name, page, path, title, desc in JOBS:
    body = convert(open(f"{OPS}/{name}.md", encoding="utf-8").read(), name)
    open(f"{PAGES}/{page}", "w", encoding="utf-8").write(
        f"<!--path:{path}-->\n<!--title:{title}-->\n<!--desc:{desc}-->\n<!-- 自動生成: site-dev/legal_from_ops.py（元は受注・業務部の ops/legal/{name}.md） -->\n{body}\n")
    print("wrote", page)
