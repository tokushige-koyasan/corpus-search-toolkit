#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
kanji_pattern.py — 漢字の語から検索式（正規表現）を作る（v1.4.0 追加）

未校正の OCR テキスト（NDLOCR 由来。1行＝底本の1列、底本の字体のまま、
判読できない字は 〓）を探すための式を、語から機械的に作る。出力した式は、
crosssearch.py の --pattern にそのまま渡す（variants.py と同じ位置づけ）。
本文は書き換えない。使った式が記録に残る。

作る式:
  1) 字の対応表（data/kanji_groups.tsv）で同じ組の字を、文字クラスにする。
       jitai  ＝字体の組（即卽・仏佛 など）。常に効く。
       godoku ＝OCR の誤読の組（荼茶 など）。--godoku を付けたときだけ効く。
       geta   ＝OCR の出力で 〓 になる字（敎・淸）。--geta を付けたときだけ、
               その字と同じ組の字のクラスに 〓 を加える。
  2) --join を付けると、字と字の間に「記号」と行の境を許す（行をつないで探す）。
       記号＝漢字・仮名・英数字・〓 のほかの字（改行・空白・括弧・訓点の記号を含む）。
       式では [^0-9A-Za-z\\u3040-\\u30ff\\u3400-\\u9fff\\uf900-\\ufaff\\U00020000-\\U0003fffd〓]
       --join page : 同じ頁の中の行をつなぐ（頁マーカーの行はまたがない）
       --join koma : 同じコマの中の行をつなぐ（右頁→左頁の頁マーカーだけをまたぐ。プリセットだけ）
       --join all  : 頁もコマもまたぐ（--join だけを書いたときの既定）
     頁マーカーの形は --marker で渡す（プリセット名 dnbz、または行全体に当たる正規表現。
     既定は dnbz＝dainihon-bukkyo-zensho）。

使用例:
  python3 scripts/kanji_pattern.py 即身成仏
    → [即卽]身成[仏佛]
  python3 scripts/kanji_pattern.py 曼荼羅 --godoku
    → 曼[荼茶]羅
  python3 scripts/kanji_pattern.py 伝教大師 --geta
    → [伝傳][教敎〓]大師
  python3 scripts/crosssearch.py \\
    --pattern "$(python3 scripts/kanji_pattern.py 即身成仏 --join)" --label 即身成仏 \\
    --root dnbz=../dainihon-bukkyo-zensho/texts --marker dnbz --kwic hits.tsv > matrix.tsv

注意: 語は文字どおりに扱う（正規表現の記号は効かない）。対応表の組は「同じ字として
探す」ためのもので、別の字としても使われる字（余と餘、予と豫、弁と辨 など）や、
底本どおりの字（茶・閣・婆・綠）にも当たる。当たった箇所は KWIC と画像で確かめること。
"""
import argparse, os, re, sys

GETA = '\u3013'  # 〓
# 記号でない字（漢字・仮名・英数字・〓）。式に書き出すときは \u の形にする
KEEP = r'0-9A-Za-z\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003fffd' + GETA
SYMBOL = '[^' + KEEP + ']'

# 頁マーカーのプリセット。marker＝頁マーカーの行、within＝同じコマの中でまたいでよい頁マーカーの行、
# skip＝本文でない行（そのまままたぐ）
PRESETS = {
    'dnbz': {
        'marker': r'【v\d{3} コマ\d{3}[右左] [^\n]*】',
        'within': r'【v\d{3} コマ\d{3}左 [^\n]*】',
        'skip': ['〔本文なし（NDLOCR出力なし）〕', '〔この頁に、この文献の行なし（分割の指定による）〕'],
    },
}

DEFAULT_TABLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'kanji_groups.tsv')


def load_table(path, rows):
    with open(path, encoding='utf-8-sig', newline='') as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip('\r\n')
            if not line.strip() or line.startswith('#'):
                continue
            a = line.split('\t')
            kind = a[0].strip()
            chars = a[1].strip() if len(a) > 1 else ''
            if kind not in ('jitai', 'godoku', 'geta'):
                sys.exit(f'{path}:{n}: kind は jitai・godoku・geta のどれか: {kind}')
            if (kind == 'geta' and len(chars) < 1) or (kind != 'geta' and len(chars) < 2):
                sys.exit(f'{path}:{n}: chars の字数が足りない: {line}')
            rows.append((kind, chars))


class Groups:
    """共通の字でつながる組（union-find）"""
    def __init__(self):
        self.par = {}

    def find(self, x):
        self.par.setdefault(x, x)
        while self.par[x] != x:
            self.par[x] = self.par[self.par[x]]
            x = self.par[x]
        return x

    def union(self, chars):
        r = self.find(chars[0])
        for c in chars[1:]:
            self.par[self.find(c)] = r

    def members(self, c):
        if c not in self.par:
            return [c]
        r = self.find(c)
        return [x for x in self.par if self.find(x) == r]


def cls(chars):
    """文字クラス（1字ならその字）。先頭は検索語の字、あとは符号位置の順、〓 は最後"""
    if len(chars) == 1:
        return re.escape(chars[0])
    return '[' + ''.join('\\' + c if c in '\\]^-' else c for c in chars) + ']'


def separator(scope, marker):
    if scope == 'page':
        return SYMBOL + '*'
    p = PRESETS.get(marker)
    if scope == 'koma':
        if not p:
            sys.exit('--join koma は、プリセットの頁マーカー（--marker dnbz）でだけ使える')
        alts = [p['within']] + [re.escape(s) for s in p['skip']]
    elif p:
        alts = [p['marker']] + [re.escape(s) for s in p['skip']]
    else:
        try:
            re.compile(marker)
        except re.error as e:
            sys.exit(f'--marker の正規表現が正しくない: {e}')
        alts = [marker]
    return '(?:' + '|'.join(alts + [SYMBOL]) + ')*'


def build(word, groups, geta_chars, join=None, marker='dnbz'):
    parts, used = [], []
    for c in word:
        ms = groups.members(c)
        chars = [c] + sorted(x for x in ms if x != c)
        if geta_chars and c != GETA and any(x in geta_chars for x in chars):
            chars.append(GETA)
        parts.append(cls(chars))
        if len(chars) > 1:
            used.append((c, ''.join(chars)))
    sep = separator(join, marker) if join else ''
    return sep.join(parts), used


def main():
    ap = argparse.ArgumentParser(description='漢字の語から検索式（正規表現）を作る')
    ap.add_argument('word', help='検索語（文字どおりに扱う）')
    ap.add_argument('--godoku', action='store_true', help='OCR の誤読の組（kind=godoku）も同じ字として探す')
    ap.add_argument('--geta', action='store_true', help='〓 になる字（kind=geta）と同じ組の字のクラスに 〓 を加える')
    ap.add_argument('--join', nargs='?', const='all', choices=['page', 'koma', 'all'],
                    help='字と字の間に記号と行の境を許す（page＝頁の中／koma＝コマの中／all＝頁もコマもまたぐ。既定 all）')
    ap.add_argument('--marker', default='dnbz', help='頁マーカーの行（プリセット名 dnbz、または正規表現）。--join koma・all で使う')
    ap.add_argument('--table', action='append', default=[], help='追加の対応表（複数可。形は data/kanji_groups.tsv と同じ）')
    ap.add_argument('--no-default-table', action='store_true', help='同梱の対応表を読まない（--table だけを使う。どちらも無ければ字はそのまま）')
    ap.add_argument('--list', action='store_true', help='クラスにした字を標準エラーに出す（記録用）')
    a = ap.parse_args()

    rows = []
    if not a.no_default_table:
        if not os.path.isfile(DEFAULT_TABLE):
            sys.exit(f'対応表が無い: {DEFAULT_TABLE}')
        load_table(DEFAULT_TABLE, rows)
    for t in a.table:
        if not os.path.isfile(t):
            sys.exit(f'対応表が無い: {t}')
        load_table(t, rows)
    groups, geta_chars = Groups(), set()
    for kind, chars in rows:
        if kind == 'jitai' or (kind == 'godoku' and a.godoku):
            groups.union(chars)
        elif kind == 'geta' and a.geta:
            geta_chars.update(chars)
    rx, used = build(a.word, groups, geta_chars, a.join, a.marker)
    try:
        re.compile(rx)
    except re.error as e:
        sys.exit(f'作った式が正規表現として正しくない: {e}')
    print(rx)
    if a.list:
        for c, chars in used:
            print(f'  {c}: {chars}', file=sys.stderr)


if __name__ == '__main__':
    main()
