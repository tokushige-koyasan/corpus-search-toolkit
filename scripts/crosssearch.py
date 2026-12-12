#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
crosssearch.py — コーパス横断検索ランナー（検索マトリクス表の機械出力）

variants.py の正規表現（または任意の正規表現・複数可）を、指定した
コーパスルート群の全テキストに適用し、調査報告に転記できる
「検索語 × コーパス」マトリクス（ファイル数・総ヒット数）をTSVで出す。
--kwic で前後文脈付きの一致一覧（KWIC）も別TSVに出力する。

使用例:
  python3 scripts/crosssearch.py \
    --pattern "v[aā]j{1,2}[iī]r{1,2}[iī]y{1,2}[aā]" --label vajiriya \
    --root pali=../pali-corpus/texts --root sarit=../sarit-corpus/texts_iast \
    --kwic hits.tsv
検索対象は各rootの配下の *.txt 全件（サブフォルダ含む）。
デーヴァナーガリー原表記の層（sarit texts/ 等）ではなく、ローマ字層
（texts_iast/ 等）を指定すること。
走査の前に root を確かめ、--root が name=path の形でないとき・フォルダが無いとき・
*.txt が1件も無いときはエラーを標準エラーに出して終了する（終了コード 2。標準出力と
KWIC には何も書かない）。root ごとの走査ファイル数も標準エラーに出す。

--marker（v1.4.0 追加）: 頁マーカーの行の正規表現（行全体に当たる形。プリセット名 dnbz
でもよい）を渡すと、マトリクスに units_with_hits・body_hits の2列、KWIC に unit の1列を
足す。unit は、一致の始まる位置の直前の頁マーカーから取った単位（正規表現に括弧の組が
あればその1つ目、無ければマーカーの行全体。dnbz では「v003 コマ008」＝冊とコマ）。
頁マーカーの行の中から始まる一致は unit を「(marker)」、最初の頁マーカーより前（ヘッダー）
の一致は unit を空にし、どちらも units_with_hits・body_hits には数えない。
--marker を付けないときの出力は、v1.3.2 と同じである。
"""
import argparse, bisect, csv, os, re, sys, unicodedata

# 頁マーカーのプリセット（行全体に当たる形。括弧の1つ目が unit）
MARKER_PRESETS = {
    'dnbz': r'^【(v\d{3} コマ\d{3})[右左] [^\n]*】$',   # dainihon-bukkyo-zensho（unit＝冊とコマ）
}

def iter_txt(root):
    for r, _, fs in os.walk(root):
        for f in sorted(fs):
            if f.endswith('.txt'):
                yield os.path.join(r, f)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pattern', action='append', required=True, help='正規表現（複数可）')
    ap.add_argument('--label', action='append', help='patternと同数のラベル（省略時はパターン自身）')
    ap.add_argument('--root', action='append', required=True, help='name=path 形式（複数可）')
    ap.add_argument('--kwic', help='KWIC出力先TSV（前後60字）')
    ap.add_argument('--nfc', action='store_true', help='読み込み時にNFC正規化（結合文字対策）')
    ap.add_argument('--marker', help='頁マーカーの行の正規表現、またはプリセット名（dnbz）。マトリクスに units_with_hits・body_hits、KWIC に unit の列を足す')
    a = ap.parse_args()
    labels = a.label if a.label else a.pattern
    pats = [re.compile(p, re.IGNORECASE) for p in a.pattern]
    mk = None
    if a.marker:
        try:
            mk = re.compile(MARKER_PRESETS.get(a.marker, a.marker), re.MULTILINE)
        except re.error as e:
            print(f'--marker の正規表現が正しくない: {e}', file=sys.stderr)
            sys.exit(2)

    # root の確認（走査・出力の前に済ませる）
    bad = [r for r in a.root if '=' not in r]
    if bad:
        for r in bad:
            print(f'--root は name=path の形で指定する: {r}', file=sys.stderr)
        sys.exit(2)
    roots = [r.split('=', 1) for r in a.root]
    missing = [(name, path) for name, path in roots if not os.path.isdir(path)]
    if missing:
        for name, path in missing:
            print(f'root "{name}" のフォルダが無い: {path}', file=sys.stderr)
        sys.exit(2)
    scan = [(name, path, list(iter_txt(path))) for name, path in roots]
    empty = [(name, path) for name, path, files in scan if not files]
    if empty:
        for name, path in empty:
            print(f'root "{name}" に .txt が無い: {path}', file=sys.stderr)
        sys.exit(2)
    for name, path, files in scan:
        print(f'root {name}: {len(files)} .txt files', file=sys.stderr)

    kw = None
    if a.kwic:
        kw = csv.writer(open(a.kwic, 'w', encoding='utf-8', newline=''), delimiter='\t', lineterminator='\n')
        kw.writerow(['label','corpus','file','match','pre','post'] + (['unit'] if mk else []))

    # マトリクス集計
    mat = {}
    for name, path, files in scan:
        for lab in labels: mat[(lab, name)] = [0, 0, set(), 0]  # files, hits, units, body hits
        for fp in files:
            t = open(fp, encoding='utf-8', errors='replace').read()
            if a.nfc: t = unicodedata.normalize('NFC', t)
            if mk:
                spans = [(m.start(), m.end(), m.group(1) if mk.groups else m.group(0)) for m in mk.finditer(t)]
                starts = [sp[0] for sp in spans]
            for lab, rx in zip(labels, pats):
                ms = list(rx.finditer(t))
                if ms:
                    mat[(lab, name)][0] += 1
                    mat[(lab, name)][1] += len(ms)
                    units = []
                    if mk:
                        for m in ms:
                            i = bisect.bisect_right(starts, m.start()) - 1
                            if i < 0:
                                units.append('')            # 最初の頁マーカーより前
                            elif m.start() < spans[i][1]:
                                units.append('(marker)')    # 頁マーカーの行の中
                            else:
                                units.append(spans[i][2])
                                mat[(lab, name)][2].add(spans[i][2])
                                mat[(lab, name)][3] += 1
                    if kw:
                        for k, m in enumerate(ms):
                            s, e = m.span()
                            kw.writerow([lab, name, os.path.relpath(fp, path),
                                         m.group(0),
                                         t[max(0,s-60):s].replace('\n',' '),
                                         t[e:e+60].replace('\n',' ')] + ([units[k]] if mk else []))
    # 出力
    w = csv.writer(sys.stdout, delimiter='\t', lineterminator='\n')
    w.writerow(['label','corpus','files_with_hits','total_hits'] + (['units_with_hits','body_hits'] if mk else []))
    for (lab, name), (nf, nh, us, nb) in mat.items():
        w.writerow([lab, name, nf, nh] + ([len(us), nb] if mk else []))

if __name__ == '__main__':
    main()
