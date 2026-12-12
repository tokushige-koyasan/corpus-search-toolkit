#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ndlocr_strip_hashira.py — 柱と同じ文字列の本文の行を除いた写しを作る（v1.4.0 追加）

NDLOCR 由来のテキストでは、柱（版面の外の書名・巻次）が本文の行として読まれて
いることがあり、書名で探すと柱の行が多く当たる。このスクリプトは、頁マーカーの
「柱:」の欄を手がかりに、柱と同じ文字列の本文の行を除いた写しを、別のフォルダに
作る。もとのファイルは変えない。写しを crosssearch.py の --root に渡して使う。

規則（粗い方法。既定では使わず、書名などを探すときにだけ使う）:
  1) 冊ごとに、頁マーカーの「柱:」の欄の文字列を集める（欄に空白で区切られた
     複数の文字列があるときも、欄の全体を1つの文字列とする）。
  2) 文字列から記号を除く。記号＝漢字・仮名・英数字・〓 のほかの字。式では
     [^0-9A-Za-z\\u3040-\\u30ff\\u3400-\\u9fff\\uf900-\\ufaff\\U00020000-\\U0003fffd〓]
  3) その冊の頁マーカーに 2回以上（--min-count）出て、2字以上（--min-len）ある
     文字列を、その冊の「柱の文字列」とする。
  4) 本文の行（頁マーカーでも空行でもない行。最初の頁マーカーより前の行は対象外）
     のうち、記号を除くと、その行のある冊の「柱の文字列」のどれかと同じになる行を除く。
見出しの行（巻首の題など）も、柱と同じ文字列なら除かれる。除いた行は、すべて
removed_lines.tsv（file・line_no・vol・text）に書き出すので、目で確かめられる。

頁マーカーの形は --marker で渡す。プリセット dnbz は dainihon-bukkyo-zensho の形。
ほかの形のときは、行全体に当たる正規表現に、名前つきの組 (?P<vol>…)（冊）と
(?P<hashira>…)（柱の欄）を入れて渡す。

使用例:
  python3 scripts/ndlocr_strip_hashira.py \\
    --indir ../dainihon-bukkyo-zensho/texts --outdir /tmp/dnbz_nohashira
  python3 scripts/crosssearch.py --pattern 本光國師日記 \\
    --root dnbz=/tmp/dnbz_nohashira --marker dnbz

dainihon-bukkyo-zensho v1.4.0 の texts/ 1,536ファイルでの実測: 柱の文字列 4,601、
除いた行 16,549（149冊）。
"""
import argparse, collections, os, re, sys

GETA = chr(0x3013)  # 〓
SYMBOL = re.compile('[^0-9A-Za-z%s-%s%s-%s%s-%s%s-%s%s]' % (
    chr(0x3040), chr(0x30ff), chr(0x3400), chr(0x9fff), chr(0xf900), chr(0xfaff),
    chr(0x20000), chr(0x3fffd), GETA))

MARKER_PRESETS = {
    # dainihon-bukkyo-zensho:【v003 コマ008右 通p.8｜八宗綱要二巻p.2 柱頁:二 柱:八宗綱要上】
    # 「柱:」の欄の後ろに「同頁別文献あり(…)」「重複コマ(…)につき本文省略」「Manifest範囲外(…)」が続くことがある
    'dnbz': (r'^【(?P<vol>v\d{3}) コマ\d{3}[右左] [^\n]*?'
             r'(?: 柱:(?P<hashira>[^\n]*?))?'
             r'(?: 同頁別文献あり[^\n]*| 重複コマ[^\n]*| Manifest範囲外[^\n]*)?】$'),
}


def iter_txt(root):
    for r, _, fs in os.walk(root):
        for f in sorted(fs):
            if f.endswith('.txt'):
                yield os.path.join(r, f)


def main():
    ap = argparse.ArgumentParser(description='柱と同じ文字列の本文の行を除いた写しを作る')
    ap.add_argument('--indir', required=True, help='もとのテキストのフォルダ（配下の *.txt。サブフォルダを含む）')
    ap.add_argument('--outdir', required=True, help='写しを書き出すフォルダ（無いか、空であること）')
    ap.add_argument('--marker', default='dnbz', help='頁マーカーの行（プリセット名 dnbz、または (?P<vol>…) と (?P<hashira>…) を含む正規表現）')
    ap.add_argument('--min-count', type=int, default=2, help='柱の文字列とみなす出現回数の下限（既定 2）')
    ap.add_argument('--min-len', type=int, default=2, help='柱の文字列とみなす字数の下限（記号を除いた字数。既定 2）')
    ap.add_argument('--removed', help='除いた行の一覧の出力先（既定は <outdir>/removed_lines.tsv）')
    a = ap.parse_args()

    try:
        mk = re.compile(MARKER_PRESETS.get(a.marker, a.marker))
    except re.error as e:
        sys.exit(f'--marker の正規表現が正しくない: {e}')
    if 'vol' not in mk.groupindex or 'hashira' not in mk.groupindex:
        sys.exit('--marker の正規表現には (?P<vol>…) と (?P<hashira>…) が要る')
    if not os.path.isdir(a.indir):
        sys.exit(f'--indir のフォルダが無い: {a.indir}')
    indir, outdir = os.path.realpath(a.indir), os.path.realpath(a.outdir)
    if outdir == indir or outdir.startswith(indir + os.sep):
        sys.exit('--outdir は、--indir とその配下のほかの場所にする（もとのファイルは変えない）')
    if os.path.exists(outdir) and (not os.path.isdir(outdir) or os.listdir(outdir)):
        sys.exit(f'--outdir は、無いか、空であること: {a.outdir}')
    files = list(iter_txt(indir))
    if not files:
        sys.exit(f'--indir に .txt が無い: {a.indir}')

    # 1回目: 冊ごとに、柱の欄の文字列を数える
    texts, count, n_marker = {}, collections.defaultdict(collections.Counter), 0
    for fp in files:
        with open(fp, encoding='utf-8', newline='') as f:
            lines = f.read().split('\n')
        texts[fp] = lines
        for x in lines:
            m = mk.match(x)
            if m:
                n_marker += 1
                if m.group('hashira'):
                    count[m.group('vol')][SYMBOL.sub('', m.group('hashira'))] += 1
    if not n_marker:
        sys.exit('頁マーカーの行が1つも無い（--marker の形を確かめる）')
    hashira = {v: {k for k, n in c.items() if n >= a.min_count and len(k) >= a.min_len}
               for v, c in count.items()}

    # 2回目: 柱と同じ文字列の本文の行を除いて書き出す
    os.makedirs(outdir, exist_ok=True)
    removed, vols_removed = [], set()
    for fp in files:
        rel = os.path.relpath(fp, indir)
        out, vol = [], None
        for i, x in enumerate(texts[fp], 1):
            m = mk.match(x)
            if m:
                vol = m.group('vol')
            elif vol is not None and x and SYMBOL.sub('', x) in hashira.get(vol, ()):
                removed.append((rel, i, vol, x))
                vols_removed.add(vol)
                continue
            out.append(x)
        op = os.path.join(outdir, rel)
        os.makedirs(os.path.dirname(op), exist_ok=True)
        with open(op, 'w', encoding='utf-8', newline='') as f:
            f.write('\n'.join(out))
    rp = a.removed or os.path.join(outdir, 'removed_lines.tsv')
    with open(rp, 'w', encoding='utf-8', newline='') as f:
        f.write('file\tline_no\tvol\ttext\n')
        for r in removed:
            f.write('%s\t%d\t%s\t%s\n' % r)
    print(f'files: {len(files)}  markers: {n_marker}  hashira strings: {sum(len(s) for s in hashira.values())}'
          f'  removed lines: {len(removed)}  volumes with removed lines: {len(vols_removed)}', file=sys.stderr)
    print(f'removed lines list: {rp}', file=sys.stderr)


if __name__ == '__main__':
    main()
