"""CleanHour – Türkiye saatlik karbon yoğunluğu.

EPİAŞ Şeffaflık Platformu'ndan son 30 günün kaynak bazlı gerçek zamanlı üretim
(rt-gen, lisanslı santraller) ve YEKDEM lisanssız üretim (ren-ul-gen; çatı ve küçük
GES'lerin çoğu burada) verilerini birleştirir, saatlik karbon yoğunluğunu (gCO2/kWh)
hesaplar ve data.json'a yazar. Lisanssız veri ~1 ay gecikmeli yayımlandığı için dönem,
lisanssız verinin bulunduğu son 30 tam gündür. Karşılaştırma için bir yaz dönemi de hesaplanır.

Kullanım:  python fetch.py            (kimlik bilgileri .env'den okunur)
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from eptr2 import EPTR2

DAYS = 30
OUT = Path(__file__).with_name("data.json")

# IPCC AR5 (WG3 Annex III) yaşam döngüsü medyanları, gCO2eq/kWh
EF = {
    "kömür": 820,
    "doğalgaz": 490,
    "güneş": 45,
    "rüzgar": 11,
    "hidro": 24,
    "jeotermal": 38,
    "biyokütle": 230,
}

# EPİAŞ rt-gen sütunu (küçük harf) -> kaynak grubu.
SOURCE_MAP = {
    "lignite": "kömür",
    "blackcoal": "kömür",
    "importcoal": "kömür",
    "asphaltitecoal": "kömür",  # asfaltit bir kömür türü
    "naturalgas": "doğalgaz",
    "lng": "doğalgaz",          # sıvılaştırılmış doğalgaz
    "sun": "güneş",
    "wind": "rüzgar",
    "dammedhydro": "hidro",
    "river": "hidro",
    "geothermal": "jeotermal",
    "biomass": "biyokütle",
}
# Lisanssız (ren-ul-gen) sütunları -> kaynak grubu. "diger" ve "toplam" hesaba girmez.
UL_MAP = {
    "gunes": "güneş",
    "ruzgar": "rüzgar",
    "kanaltipi": "hidro",      # kanal tipi HES
    "biyokutle": "biyokütle",
    "biyogaz": "biyokütle",
}
# Üretim olmayan / meta sütunlar
NON_GEN = {"date", "hour", "time", "total", "toplam", "importexport"}
SUMMER = (date(2026, 7, 1), date(2026, 7, 30))

PEAK = range(17, 22)   # 17:00–21:59  (puant)
SOLAR = range(10, 15)  # 10:00–14:59


def client() -> EPTR2:
    load_dotenv()
    user, pw = os.getenv("EPTR_USERNAME"), os.getenv("EPTR_PASSWORD")
    if not user or not pw:
        sys.exit("HATA: .env içinde EPTR_USERNAME ve EPTR_PASSWORD tanımlı olmalı (.env.example'a bakın).")
    return EPTR2(username=user, password=pw, use_dotenv=False, recycle_tgt=True)


def call_chunked(eptr: EPTR2, key: str, start: date, end: date, step: int = 7) -> pd.DataFrame:
    """Uzun aralıkları haftalık parçalarla ve tekrar denemeyle çeker (zaman aşımına karşı)."""
    parts, d = [], start
    while d <= end:
        e = min(d + timedelta(days=step - 1), end)
        for attempt in range(3):
            try:
                raw = eptr.call(key, start_date=d.isoformat(), end_date=e.isoformat())
                df = pd.DataFrame(raw)
                if len(df):
                    parts.append(df)
                break
            except Exception as ex:  # noqa: BLE001
                print(f"  [{key} {d}..{e}] deneme {attempt + 1} hata: {type(ex).__name__}")
        d = e + timedelta(days=1)
    if not parts:
        return pd.DataFrame()
    df = pd.concat(parts, ignore_index=True)
    df.columns = [str(c).lower() for c in df.columns]
    df["ts"] = pd.to_datetime(df["date"], utc=True).dt.tz_convert("Europe/Istanbul")
    return df.drop_duplicates(subset="ts").sort_values("ts").reset_index(drop=True)


def latest_ul_end(eptr: EPTR2) -> date:
    """Lisanssız verinin bulunduğu son tam günü bulur."""
    end = date.today() - timedelta(days=1)
    df = call_chunked(eptr, "ren-ul-gen", end - timedelta(days=70), end, step=10)
    if df.empty:
        sys.exit("HATA: Son 70 günde lisanssız üretim verisi bulunamadı.")
    counts = df.groupby(df["ts"].dt.date).size()
    full = counts[counts >= 23]
    return max(full.index)


def build(eptr: EPTR2, start: date, end: date) -> pd.DataFrame:
    print(f"Dönem {start} → {end}: lisanslı (rt-gen) çekiliyor...")
    lic = call_chunked(eptr, "rt-gen", start, end)
    print(f"  {len(lic)} saat, sütunlar: {[c for c in lic.columns if c not in ('ts',)]}")
    print("  lisanssız (ren-ul-gen) çekiliyor...")
    ul = call_chunked(eptr, "ren-ul-gen", start, end)
    print(f"  {len(ul)} saat, sütunlar: {[c for c in ul.columns if c not in ('ts',)]}")
    if lic.empty or ul.empty:
        sys.exit("HATA: Dönem için veri eksik.")
    ul = ul.rename(columns={c: f"ul_{c}" for c in ul.columns if c != "ts"})
    return lic.merge(ul, on="ts", how="inner")


def compute(df: pd.DataFrame) -> dict:
    df = df.reset_index(drop=True)
    lic_cols = [c for c in df.columns if not c.startswith("ul_") and c not in NON_GEN | {"ts"}
                and pd.api.types.is_numeric_dtype(df[c])]
    ul_cols = [c for c in df.columns if c.startswith("ul_") and c[3:] not in NON_GEN
               and pd.api.types.is_numeric_dtype(df[c])]
    other_cols = [c for c in lic_cols if c not in SOURCE_MAP] + [c for c in ul_cols if c[3:] not in UL_MAP]

    groups = pd.DataFrame(index=df.index)
    for col, grp in SOURCE_MAP.items():
        if col in df.columns:
            groups[grp] = groups.get(grp, 0) + df[col].fillna(0).clip(lower=0)
    for col, grp in UL_MAP.items():
        if f"ul_{col}" in df.columns:
            groups[grp] = groups.get(grp, 0) + df[f"ul_{col}"].fillna(0).clip(lower=0)
    other = df[other_cols].fillna(0).clip(lower=0).sum(axis=1) if other_cols else pd.Series(0.0, index=df.index)

    known = groups.sum(axis=1)
    emis = sum(groups[g] * EF[g] for g in groups.columns)
    # "diğer" kaynakların EF'i tanımlı olmadığı için CI, sınıflandırılmış üretim üzerinden hesaplanır.
    df["ci"] = emis / known
    df["hour_of_day"] = df["ts"].dt.hour
    df = df[known > 0]

    prof = df.groupby("hour_of_day")["ci"].agg(["mean", "min", "max"]).reindex(range(24))
    peak = df.loc[df.hour_of_day.isin(PEAK), "ci"].mean()
    solar = df.loc[df.hour_of_day.isin(SOLAR), "ci"].mean()

    total_gen = known.sum() + other.sum()
    mix = {g: round(float(groups[g].sum() / total_gen * 100), 2) for g in groups.columns}
    mix["diğer"] = round(float(other.sum() / total_gen * 100), 2)

    r = lambda x: round(float(x), 1)
    return {
        "title": "CleanHour – Türkiye saatlik karbon yoğunluğu",
        "unit": "gCO2/kWh",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "period": {"start": df["ts"].min().date().isoformat(), "end": df["ts"].max().date().isoformat(),
                   "hours": int(len(df))},
        "mean_ci_30d": r(df["ci"].mean()),
        "peak_minus_solar": {"peak_window": "17-22", "solar_window": "10-15",
                             "peak_mean": r(peak), "solar_mean": r(solar), "diff": r(peak - solar)},
        "profile": [{"hour": int(h), "mean": r(row["mean"]), "min": r(row["min"]), "max": r(row["max"])}
                    for h, row in prof.iterrows()],
        "mix_share_pct": mix,
        "other_columns": other_cols,
        "emission_factors": EF,
        "source": "EPİAŞ Şeffaflık Platformu (rt-gen + YEKDEM lisanssız üretim); emisyon faktörleri: IPCC AR5",
    }


def print_summary(d: dict) -> None:
    p = d["peak_minus_solar"]
    print(f"\n{d['title']}\nDönem: {d['period']['start']} → {d['period']['end']} ({d['period']['hours']} saat)\n")
    print("Saat   Ort.   Min    Maks   (gCO2/kWh)")
    for x in d["profile"]:
        print(f"{x['hour']:02d}:00 {x['mean']:6.1f} {x['min']:6.1f} {x['max']:6.1f}")
    print(f"\n30 günlük ortalama CI      : {d['mean_ci_30d']:.1f} g/kWh")
    print(f"17–22 ortalaması           : {p['peak_mean']:.1f} g/kWh")
    print(f"10–15 ortalaması           : {p['solar_mean']:.1f} g/kWh")
    print(f"Fark (17–22 − 10–15)       : {p['diff']:+.1f} g/kWh")
    print(f"'Diğer' kaynak payı        : %{d['mix_share_pct']['diğer']:.2f}  {d['other_columns']}")
    print(f"\n→ {OUT.name} yazıldı.")


def main() -> None:
    eptr = client()
    end = latest_ul_end(eptr)
    start = end - timedelta(days=DAYS - 1)
    data = compute(build(eptr, start, end))
    summer = compute(build(eptr, *SUMMER))
    data["summer"] = {k: summer[k] for k in ("period", "mean_ci_30d", "peak_minus_solar", "profile", "mix_share_pct")}
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print_summary(data)
    p = summer["peak_minus_solar"]
    print(f"\nYAZ ({summer['period']['start']} → {summer['period']['end']}): ort {summer['mean_ci_30d']:.1f}, "
          f"17–22 {p['peak_mean']:.1f}, 10–15 {p['solar_mean']:.1f}, fark {p['diff']:+.1f} g/kWh, "
          f"güneş payı %{summer['mix_share_pct'].get('güneş', 0):.1f}")


if __name__ == "__main__":
    main()
