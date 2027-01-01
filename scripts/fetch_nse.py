"""Writes the newest NIFTY option settlement prices from NSE's daily F&O file to nse.json.

Looks for today's file first (India time), then goes back day by day: weekends and holidays have
none. The expiry is the nearest one after the file's day. Only strikes within 1000 points of the
close are kept. "checked" is the last day known to be settled: its file was found, or it was still
missing late in the evening, so it was a holiday. Nothing is downloaded once today is settled.

With --wait it stays from 4:15 PM India time until today is settled, because GitHub starts timed runs
hours late: a run that starts early waits for NSE, and the evening does not depend on a run at that hour.
"""
import csv, io, json, pathlib, subprocess, sys, tempfile, time, zipfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal

UA = ('Mozilla/5.0 (Linux; Android 14; wv) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Version/4.0 Chrome/140.0.0.0 Mobile Safari/537.36')
URL = 'https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{}_F_0000.csv.zip'


OUT = pathlib.Path(__file__).resolve().parent.parent / 'nse.json'


class Refused(Exception):
    """NSE does not want requests from here, so this run stops instead of asking again."""


def plain(text):
    return format(Decimal(text.strip()).normalize(), 'f')


def india():
    return datetime.now(timezone(timedelta(hours=5, minutes=30)))


def main():
    now = day = india()
    old = json.loads(OUT.read_text()) if OUT.exists() else {'date': '', 'checked': ''}
    if old['checked'] >= now.strftime('%Y-%m-%d'):
        return print('Already up to date:', old['date'])
    for _ in range(10):
        with tempfile.NamedTemporaryFile() as f:
            code = subprocess.run(['curl', '-sS', '-m', '60', '-A', UA, '-o', f.name, '-w', '%{http_code}',
                                   URL.format(day.strftime('%Y%m%d'))], capture_output=True, text=True)
            if code.stdout == '200':
                z = zipfile.ZipFile(f.name)
                rows = list(csv.DictReader(io.StringIO(z.read(z.namelist()[0]).decode('utf-8-sig'))))
                break
        if code.stdout in ('401', '403'):
            raise Refused(f'NSE refused this computer: code {code.stdout}')
        if code.stdout != '404':
            sys.exit(f'NSE download failed: code {code.stdout} {code.stderr}')
        day -= timedelta(days=1)
    else:
        sys.exit('NSE has no file for the last 10 days')

    date = day.strftime('%Y-%m-%d')
    rows = [r for r in rows if r['FinInstrmTp'] == 'IDO' and r['TckrSymb'] == 'NIFTY' and r['XpryDt'] > date]
    expiry = min(r['XpryDt'] for r in rows)
    rows = [r for r in rows if r['XpryDt'] == expiry]
    close = Decimal(rows[0]['UndrlygPric'])
    prices = {}
    for r in rows:
        strike = Decimal(r['StrkPric'])
        if strike % 100 == 0 and abs(strike - close) <= 1000:
            prices.setdefault(str(int(strike)), ['', ''])[0 if r['OptnTp'] == 'CE' else 1] = plain(r['SttlmPric'])
    settled = now if day == now or now.hour >= 23 else now - timedelta(days=1)
    new = {'date': date, 'checked': settled.strftime('%Y-%m-%d'), 'expiry': expiry, 'close': plain(str(close)),
           'prices': dict(sorted(prices.items()))}
    if new['date'] < old['date'] or new == old:
        return print('Nothing new:', old['date'])
    OUT.write_text(json.dumps(new, separators=(',', ':')) + '\n')
    print('Prices of', date, 'expiry', expiry)


def wait():
    start = time.time()
    while True:
        now = india()
        minute = now.hour * 60 + now.minute
        if minute >= 19 * 60:   # before that NSE has never had the day's file
            try:
                main()
            except (SystemExit, OSError, zipfile.BadZipFile) as e:
                print(now.strftime('%H:%M'), 'will try again:', e)
        checked = json.loads(OUT.read_text())['checked']
        if checked >= now.strftime('%Y-%m-%d') or minute >= 23 * 60 + 10 or time.time() - start > 345 * 60:   # GitHub stops a run after 6 hours
            return
        time.sleep(180)


try:
    now = india()
    if '--wait' in sys.argv and now.weekday() < 5 and (16, 15) <= (now.hour, now.minute) < (23, 0):
        wait()
    else:
        main()
except Refused as e:
    sys.exit(str(e))
