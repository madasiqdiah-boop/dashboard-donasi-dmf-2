"""Menu 🤝 CRM Donatur di Dashboard DMF 2: penyajian data donatur (tanpa antrean/tugas harian).

Isi: siapa donatur, sudah TF berapa kali, siapa yang berhenti & dugaan sebabnya, segmen, retensi
(berapa persen donatur baru TF lagi), donatur ulang per CS / program / nominal pertama, kualitas data RECAP.
Logika profil & segmen di crm.py (sama dengan Panel DMF).
"""
from __future__ import annotations

import datetime as dt
import io

import pandas as pd
import streamlit as st

import crm
import data_source as ds

POTENSI_ARTI = "Perkiraan rupiah kalau donatur ini TF lagi: peluang TF segmennya × rata-rata nominal donatur (VIP ×1,5). Perkiraan, bukan janji."
# "Belum di-follow up" dan "Ada alasan dari donatur" butuh catatan CS: tidak ditampilkan di halaman data.
SEBAB = [k for k in crm.LABEL_SEBAB if k not in ("belum_difollowup", "kata_donatur")]
BLN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
NOMINAL_BATAS = [0, 20_000, 50_000, 100_000, 250_000, float("inf")]
NOMINAL_LABEL = ["< 20 rb", "20–50 rb", "50–100 rb", "100–250 rb", "≥ 250 rb"]


def _angka(n) -> str:
    return f"{int(round(n)):,}".replace(",", ".")


def _persen(a, b) -> str:
    return "–" if not b else f"{a / b * 100:.1f}%".replace(".", ",")


def _tgl(d: dt.date) -> str:
    return f"{d.day} {BLN[d.month - 1]} {d.year}"


def _bulan(p: pd.Period) -> str:
    return f"{BLN[p.month - 1]} {p.year}"


def _cfg(*kolom):
    return {c: st.column_config.NumberColumn(format="localized") for c in kolom}


def _tabel(rows, cfg=None):
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config=cfg or {})


@st.cache_data(ttl=300, show_spinner=False)
def _data(isi_recap: bytes, cs_json: str, garam: str, hari: dt.date):
    """RECAP → (resi, profil, kualitas data). Berat: di-cache 5 menit."""
    cs = pd.read_json(io.StringIO(cs_json))
    peta = ds.peta_alias(cs)
    resi = crm.baca_recap(isi_recap, ds.angka, garam)
    resi["cs"] = resi["cs"].map(lambda n: peta.get(ds.norm(n), n))
    aktif = set(cs.loc[cs["aktif"], "nama"])
    profil = crm.bangun_profil(resi, hari, [], aktif)
    return resi, profil, _kualitas(isi_recap, resi)


def _kualitas(isi_recap: bytes, resi: pd.DataFrame) -> dict:
    mentah = pd.read_excel(io.BytesIO(isi_recap), sheet_name="RECAP", header=0, engine="openpyxl")
    mentah = mentah[mentah["NAMA CS"].notna() | mentah["NOMOR WA DONATUR"].notna()]
    nomor = mentah["NOMOR WA DONATUR"].map(crm.kunci_donatur)
    hasil = {
        "baris": len(mentah),
        "nomor_salah": int(nomor.isna().sum()),
        "nominal_kosong": int((resi["nominal"] <= 0).sum()),
        "banyak_nama": int(resi.groupby("id")["nama"].nunique().gt(1).sum()),
        "perdana_salah": None, "gulungan_salah": None,
    }
    if "KET NOMOR" in mentah.columns:
        ket = mentah["KET NOMOR"].fillna("").astype(str).str.strip().str.upper().str.replace("PERRDANA", "PERDANA")
        tgl = pd.to_datetime(mentah["TANGGAL"], errors="coerce", dayfirst=True)
        d = pd.DataFrame({"n": nomor, "t": tgl, "ket": ket}).dropna(subset=["n", "t"])
        pertama = d.groupby("n")["t"].transform("min")
        hasil["perdana_salah"] = int(((d["ket"] == "PERDANA") & (d["t"] > pertama)).sum())
        hasil["gulungan_salah"] = int(((d["ket"] == "GULUNGAN") & (d["t"] == pertama)).sum())
    return hasil


def halaman_crm(cs: pd.DataFrame, rahasia, ambil_sheet):
    recap_id = rahasia("SHEET_DONASI_ID")
    if not recap_id:
        st.error("SHEET_DONASI_ID (sheet RECAP) belum diatur di Secrets.")
        return
    garam = str(rahasia("CRM_SALT") or rahasia("SHEET_CRM_ID") or rahasia("SHEET_ID") or "dmf-2")
    hari = crm.hari_ini()
    with st.spinner("Membaca donatur dari RECAP…"):
        try:
            isi_recap, _ = ambil_sheet(recap_id)
        except Exception as e:
            st.error(f"Gagal mengambil sheet RECAP: {e}")
            return
        resi, semua, kualitas = _data(isi_recap, cs.to_json(), garam, hari)
    if not semua:
        st.info("Belum ada donatur dengan nomor WA tercatat.")
        return

    t1, t2, t3 = st.tabs(["👥 Donatur", "🔁 Retensi", "🧹 Kualitas data"])
    with t1:
        _tab_donatur(semua)
    with t2:
        _tab_retensi(resi, hari)
    with t3:
        _tab_kualitas(kualitas)


# =========================================================
# TAB DONATUR
# =========================================================

def _tab_donatur(semua):
    hitung_cs = pd.Series([p.cs for p in semua]).value_counts()
    pilih = st.selectbox("CS", ["Semua CS"] + hitung_cs.index.tolist(), key="crm_cs",
                         format_func=lambda c: c if c == "Semua CS" else f"{c} ({hitung_cs[c]} donatur)")
    profil = semua if pilih == "Semua CS" else [p for p in semua if p.cs == pilih]
    berhenti = [p for p in profil if p.berhenti]
    ulang = [p for p in profil if p.jumlah > 1]
    total = sum(p.total for p in profil)

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Donatur (nomor unik)", _angka(len(profil)))
    k2.metric("Total donasi", crm.rb(total))
    k3.metric(f"Donatur ulang ({_angka(len(ulang))})", _persen(len(ulang), len(profil)))
    k4.metric("Donasi dari donatur ulang", _persen(sum(p.total for p in ulang), total))
    k5.metric(f"Sudah berhenti ({_angka(len(berhenti))})", _persen(len(berhenti), len(profil)))
    st.caption("Donatur = nomor WA unik di RECAP. CS donatur = CS penerima TF terakhirnya. **Potensi** = " + POTENSI_ARTI)

    # --- Sudah berhenti TF ---
    st.markdown(f"#### Sudah berhenti TF · {_angka(len(berhenti))} donatur · nilai dulu {crm.rb(sum(p.total for p in berhenti))} "
                f"· potensi balik {crm.rb(sum(p.prioritas for p in berhenti))}")
    st.caption("Berhenti = baru 1x TF dan sudah >30 hari, atau donatur ulang yang lewat 2× jarak TF biasanya. "
               "Sebab = dugaan dari data; satu donatur bisa punya beberapa sebab.")
    hit_sebab = {k: sum(any(s[0] == k for s in p.sebab) for p in berhenti) for k in SEBAB}
    pilih_stop = st.pills(
        "Sebab berhenti", ["semua"] + [k for k in SEBAB if hit_sebab[k]], key="crm_stop", label_visibility="collapsed",
        format_func=lambda k: f"Semua yang berhenti ({_angka(len(berhenti))})" if k == "semua" else f"{crm.LABEL_SEBAB[k]} ({_angka(hit_sebab[k])})",
    )

    # --- Segmen ---
    st.markdown("#### Segmen donatur")
    hit_seg = {s: sum(p.segmen == s for p in profil) for s in crm.URUT_SEGMEN}
    pilih_seg = st.pills(
        "Segmen", [s for s in crm.URUT_SEGMEN if hit_seg[s]], key="crm_seg", label_visibility="collapsed",
        format_func=lambda s: f"{crm.INFO_SEGMEN[s][0]} ({_angka(hit_seg[s])})",
    )
    if pilih_seg:
        st.caption(crm.INFO_SEGMEN[pilih_seg][1])

    # --- Berapa kali TF ---
    st.markdown("#### Berapa kali sudah TF")

    def _cocok_tf(p, n):
        return p.jumlah_tf >= 5 if n == 5 else p.jumlah_tf == n
    hit_tf = {n: [p for p in profil if _cocok_tf(p, n)] for n in range(1, 6)}
    pilih_tf = st.pills(
        "TF", list(range(1, 6)), key="crm_tf", label_visibility="collapsed",
        format_func=lambda n: f"{'5x+' if n == 5 else f'{n}x'}: {_angka(len(hit_tf[n]))} donatur · {crm.rb(sum(p.total for p in hit_tf[n]))}",
    )

    st.divider()
    tabel = [p for p in profil
             if (not pilih_seg or p.segmen == pilih_seg)
             and (not pilih_tf or _cocok_tf(p, pilih_tf))
             and (not pilih_stop or (p.berhenti and (pilih_stop == "semua" or any(s[0] == pilih_stop for s in p.sebab))))]
    judul = []
    if pilih_stop:
        judul.append("Sudah berhenti TF" + ("" if pilih_stop == "semua" else f" · {crm.LABEL_SEBAB[pilih_stop]}"))
    if pilih_seg:
        judul.append(crm.INFO_SEGMEN[pilih_seg][0])
    if pilih_tf:
        judul.append(f"TF {'5x+' if pilih_tf == 5 else f'{pilih_tf}x'}")
    st.markdown(f"#### {' · '.join(judul) or 'Semua donatur'} ({_angka(len(tabel))})")
    _tabel_donatur(tabel, bool(pilih_stop), pilih == "Semua CS", pilih)

    # --- Ringkasan ---
    st.markdown("#### Ringkasan per segmen")
    rows = []
    for s in crm.URUT_SEGMEN:
        x = [p for p in profil if p.segmen == s]
        if not x:
            continue
        rows.append({"Segmen": crm.INFO_SEGMEN[s][0], "Arti": crm.INFO_SEGMEN[s][1], "Donatur": len(x),
                     "Porsi": _persen(len(x), len(profil)), "Total donasi": sum(p.total for p in x), "Potensi": sum(p.prioritas for p in x)})
    _tabel(rows, _cfg("Total donasi", "Potensi"))

    st.markdown(f"#### Kenapa berhenti TF ({_angka(len(berhenti))} donatur)")
    rows = []
    for k in SEBAB:
        x = [p for p in berhenti if any(s[0] == k for s in p.sebab)]
        rows.append({"Dugaan sebab": crm.LABEL_SEBAB[k], "Donatur": len(x), "Dari yang berhenti": _persen(len(x), len(berhenti)),
                     "Nilai donasi dulu": sum(p.total for p in x), "Potensi balik": sum(p.prioritas for p in x)})
    _tabel(sorted(rows, key=lambda r: -r["Donatur"]), _cfg("Nilai donasi dulu", "Potensi balik"))

    if pilih == "Semua CS":
        st.markdown("#### Per CS (donatur dari TF terakhir)")
        rows = []
        for c in hitung_cs.index:
            x = [p for p in profil if p.cs == c]
            rows.append({"CS": c, "Donatur": len(x), "Donatur ulang": _persen(sum(p.jumlah > 1 for p in x), len(x)),
                         "Total donasi": sum(p.total for p in x), "VIP": sum(p.vip for p in x), "Sudah berhenti": sum(p.berhenti for p in x),
                         "Potensi balik (berhenti)": sum(p.prioritas for p in x if p.berhenti)})
        _tabel(rows, _cfg("Total donasi", "Potensi balik (berhenti)"))


def _tabel_donatur(profil, mode_berhenti: bool, tampil_cs: bool, nama_file: str):
    if not profil:
        st.info("Tidak ada donatur.")
        return
    baris = []
    for p in sorted(profil, key=lambda p: (-p.prioritas, -p.total) if mode_berhenti else (-p.total,)):
        r = {"Donatur": p.nama + (" ⭐" if p.vip else ""), "No. WA": crm.nomor_tampil(p.nomor)}
        if tampil_cs:
            r["CS"] = p.cs
        r.update({"Sudah TF (x)": p.jumlah_tf, "Total": p.total, "Rata-rata": p.rata, "Potensi": p.prioritas})
        if mode_berhenti:
            r.update({"Berhenti (hari)": p.hari_sejak,
                      "Dugaan sebab": " · ".join(t for k, t in p.sebab if k in SEBAB),
                      "TF terakhir": _tgl(p.terakhir), "Biasanya tiap (hari)": p.jeda})
        else:
            r.update({"TF pertama": _tgl(p.pertama), "TF terakhir": _tgl(p.terakhir), "Hari lalu": p.hari_sejak,
                      "Biasanya tiap (hari)": p.jeda,
                      "Status": ("Berhenti · " if p.berhenti else "") + crm.INFO_SEGMEN[p.segmen][0],
                      "Program": p.program})
        baris.append(r)
    df = pd.DataFrame(baris)
    df["Biasanya tiap (hari)"] = pd.to_numeric(df["Biasanya tiap (hari)"], errors="coerce").astype("Int64")
    st.dataframe(
        df, hide_index=True, width="stretch", height=min(600, 38 + 35 * len(df)),
        column_config={
            **_cfg("Total", "Rata-rata"),
            "Potensi": st.column_config.NumberColumn("Potensi (Rp)", format="localized", help=POTENSI_ARTI),
            "Biasanya tiap (hari)": st.column_config.NumberColumn(),
        },
    )
    st.download_button("⬇️ Unduh tabel (CSV)", df.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"donatur-{nama_file.lower().replace(' ', '-')}.csv", mime="text/csv")


# =========================================================
# TAB RETENSI
# =========================================================

def _tab_retensi(resi, hari):
    r = resi[["id", "tanggal", "nominal", "cs", "program"]].copy()
    r["tanggal"] = pd.to_datetime(r["tanggal"])
    g = r.groupby("id")
    pertama = g.first()  # resi sudah urut tanggal → CS & program TF pertama
    pertama["tgl1"] = g["tanggal"].min()
    hari1 = r["tanggal"] == r["id"].map(pertama["tgl1"])
    pertama["nom1"] = r[hari1].groupby("id")["nominal"].sum()
    pertama["total"] = g["nominal"].sum()
    pertama["ulang"] = g["tanggal"].nunique() > 1
    gap = (r["tanggal"] - r["id"].map(pertama["tgl1"])).dt.days
    for w in (30, 60, 90):
        pertama[f"r{w}"] = pertama.index.isin(r.loc[(gap > 0) & (gap <= w), "id"].unique())
    pertama["umur"] = (pd.Timestamp(hari) - pertama["tgl1"]).dt.days

    def _laju(x: pd.DataFrame, w: int) -> str:
        """% donatur yang TF lagi ≤w hari; hanya donatur yang TF pertamanya sudah ≥w hari lalu (biar adil)."""
        m = x[x["umur"] >= w]
        return _persen(int(m[f"r{w}"].sum()), len(m)) if len(m) >= 10 else "belum cukup data"

    tua = pertama[pertama["umur"] >= 90]
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("TF lagi ≤30 hari", _laju(pertama, 30))
    k2.metric("TF lagi ≤60 hari", _laju(pertama, 60))
    k3.metric("TF lagi ≤90 hari", _laju(pertama, 90))
    k4.metric("Total per donatur (≥90 hr)", crm.rb(tua["total"].mean()) if len(tua) else "–",
              help="Rata-rata total donasi donatur yang TF pertamanya sudah ≥90 hari lalu.")
    st.caption("Retensi = dari donatur baru, berapa persen yang TF lagi dalam 30/60/90 hari setelah TF pertama. "
               "Hanya dihitung untuk donatur yang TF pertamanya sudah cukup lama (≥30/60/90 hari), jadi tiap kolom bisa beda jumlah donaturnya.")
    if len(tua):
        kali = f"{tua['total'].mean() / max(tua['nom1'].mean(), 1):.1f}".replace(".", ",")
        st.caption(f"Donatur ≥90 hari: TF pertama rata-rata {crm.rb(tua['nom1'].mean())}, total sampai sekarang rata-rata "
                   f"{crm.rb(tua['total'].mean())} ({kali}× TF pertama).")

    def _baris(kunci: dict, x: pd.DataFrame) -> dict:
        return {**kunci, "Donatur baru": len(x), "TF lagi ≤30 hr": _laju(x, 30), "TF lagi ≤60 hr": _laju(x, 60),
                "TF lagi ≤90 hr": _laju(x, 90), "Pernah TF ulang": _persen(int(x["ulang"].sum()), len(x)),
                "Rata-rata TF pertama": round(x["nom1"].mean()), "Rata-rata total": round(x["total"].mean())}
    cfg = _cfg("Rata-rata TF pertama", "Rata-rata total", "Donasi baru", "Donasi kembali")

    def _urut_ulang(rows):
        def nilai(b):
            v = b["TF lagi ≤30 hr"]
            return -float(v.rstrip("%").replace(",", ".")) if v.endswith("%") else 0.0
        return sorted(rows, key=nilai)

    st.markdown("#### Per bulan donatur pertama kali TF")
    _tabel([_baris({"Bulan TF pertama": _bulan(b)}, x) for b, x in pertama.groupby(pertama["tgl1"].dt.to_period("M"))], cfg)

    st.markdown("#### Per CS penerima TF pertama")
    st.caption("CS mana yang paling banyak menjadikan donatur baru jadi donatur ulang (urut dari TF lagi ≤30 hari). Hanya CS dengan ≥20 donatur baru.")
    _tabel(_urut_ulang([_baris({"CS": c}, x) for c, x in pertama.groupby("cs") if len(x) >= 20]), cfg)

    st.markdown("#### Per nominal TF pertama")
    kelas = pd.cut(pertama["nom1"], NOMINAL_BATAS, labels=NOMINAL_LABEL, right=False)
    _tabel([_baris({"TF pertama": k}, x) for k, x in pertama.groupby(kelas, observed=True)], cfg)

    st.markdown("#### Per program TF pertama")
    prog = pertama["program"].map(crm.rapikan_program)
    _tabel(_urut_ulang([_baris({"Program": k}, x) for k, x in pertama.groupby(prog) if len(x) >= 10]), cfg)

    st.markdown("#### Per hari TF pertama")
    nama_hari = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
    _tabel([_baris({"Hari": nama_hari[k]}, x) for k, x in pertama.groupby(pertama["tgl1"].dt.dayofweek)], cfg)

    st.markdown("#### Per bulan: donasi donatur baru vs donatur kembali")
    rows = []
    for b, x in r.assign(baru=hari1).groupby(r["tanggal"].dt.to_period("M")):
        nb, nk = x.loc[x["baru"], "nominal"].sum(), x.loc[~x["baru"], "nominal"].sum()
        rows.append({"Bulan": _bulan(b), "Resi donatur baru": int(x["baru"].sum()), "Donasi baru": nb,
                     "Resi donatur kembali": int((~x["baru"]).sum()), "Donasi kembali": nk, "Porsi kembali": _persen(nk, nb + nk)})
    _tabel(rows, cfg)


# =========================================================
# TAB KUALITAS DATA
# =========================================================

def _tab_kualitas(k: dict):
    st.caption("Kesalahan input di sheet RECAP yang membuat angka donatur meleset. Dashboard hanya membaca, tidak mengubah RECAP.")
    rows = [
        {"Masalah": "Nomor WA kosong / tidak valid", "Jumlah": k["nomor_salah"],
         "Akibat": "Resi tidak terhitung sebagai donatur mana pun."},
        {"Masalah": "Satu nomor dengan beberapa nama berbeda", "Jumlah": k["banyak_nama"],
         "Akibat": "Wajar kalau beda sapaan; kalau beda orang, donasinya tergabung jadi satu donatur."},
        {"Masalah": "Nominal kosong / 0", "Jumlah": k["nominal_kosong"], "Akibat": "Total & rata-rata donatur jadi kecil."},
    ]
    if k["perdana_salah"] is not None:
        rows += [
            {"Masalah": "KET NOMOR “PERDANA” padahal nomor sudah pernah TF di hari sebelumnya", "Jumlah": k["perdana_salah"],
             "Akibat": "Resi perdana terhitung lebih banyak → biaya per resi perdana iklan tampak lebih murah dari aslinya."},
            {"Masalah": "KET NOMOR “GULUNGAN” padahal ini TF pertama nomor itu", "Jumlah": k["gulungan_salah"],
             "Akibat": "Resi perdana kurang terhitung (atau donatur dulu TF pakai nomor lain)."},
        ]
    st.metric("Baris RECAP terbaca", _angka(k["baris"]))
    _tabel(rows)
