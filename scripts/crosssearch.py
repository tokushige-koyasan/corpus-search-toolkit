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
"""
import argparse, csv, os, re, sys, unicodedata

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
    a = ap.parse_args()
    labels = a.label if a.label else a.pattern
    pats = [re.compile(p, re.IGNORECASE) for p in a.pattern]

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
        kw.writerow(['label','corpus','file','match','pre','post'])

    # マトリクス集計
    mat = {}
    for name, path, files in scan:
        for lab in labels: mat[(lab, name)] = [0, 0]  # files, hits
        for fp in files:
            t = open(fp, encoding='utf-8', errors='replace').read()
            if a.nfc: t = unicodedata.normalize('NFC', t)
            for lab, rx in zip(labels, pats):
                ms = list(rx.finditer(t))
                if ms:
                    mat[(lab, name)][0] += 1
                    mat[(lab, name)][1] += len(ms)
                    if kw:
                        for m in ms:
                            s, e = m.span()
                            kw.writerow([lab, name, os.path.relpath(fp, path),
                                         m.group(0),
                                         t[max(0,s-60):s].replace('\n',' '),
                                         t[e:e+60].replace('\n',' ')])
    # 出力
    w = csv.writer(sys.stdout, delimiter='\t', lineterminator='\n')
    w.writerow(['label','corpus','files_with_hits','total_hits'])
    for (lab, name), (nf, nh) in mat.items():
        w.writerow([lab, name, nf, nh])

if __name__ == '__main__':
    main()
