import json, re, urllib.request, datetime, pathlib, html, sys
URL = 'https://borsa.tobb.org.tr/index.php'
def clean(s):
    return re.sub(r'[▲▼▬]', '', html.unescape(re.sub(r'<[^>]+>', '', s))).strip()
def number(s):
    return float(clean(s).replace('.', '').replace(',', '.'))
def parse(page):
    date = datetime.datetime.strptime(re.search(r'Günlük Fiyat Bilgileri\s*\((\d{2}-\d{2}-\d{4})\)', page).group(1), '%d-%m-%Y').date().isoformat()
    records = []
    product = unit = ''
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', page, re.I|re.S):
        cells = re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.I|re.S)
        if len(cells)==1:
            parts = re.split(r'\s+-\s+', clean(cells[0]), maxsplit=1)
            product, unit = parts if len(parts)==2 else ('','')
        elif len(cells)==8 and product:
            r = dict(product=product, unit=unit, exchange=clean(cells[0]), time=clean(cells[1]), min=number(cells[2]), max=number(cells[3]), average=number(cells[4]), quantity=number(cells[5]), trades=number(cells[6]))
            if not 0 <= r['min'] <= r['average'] <= r['max'] or r['quantity'] <= 0: raise ValueError('Invalid price row')
            records.append(r)
    if not records: raise ValueError('No prices; previous file retained')
    return dict(source='TOBB', sourceUrl=URL, date=date, count=len(records), prices=records)
if __name__ == '__main__':
    if len(sys.argv)>1:
        page=pathlib.Path(sys.argv[1]).read_text(encoding='utf-8-sig')
    else:
        with urllib.request.urlopen(urllib.request.Request(URL, headers={'User-Agent':'CiftcininHavasi/1.0'}), timeout=60) as response:
            page=response.read().decode('utf-8-sig')
    data=parse(page)
    path=pathlib.Path('data/latest.json')
    if path.exists() and json.loads(path.read_text(encoding='utf-8-sig'))['date'] > data['date']: raise ValueError('Older source date')
    path.parent.mkdir(exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    tmp.replace(path)
    print('Records:',data['count'])