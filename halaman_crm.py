"""Menu 🤝 Follow Up Donatur (CRM) di Dashboard DMF 2. Logika di crm.py."""
from __future__ import annotations

import datetime as dt
import io

import pandas as pd
import streamlit as st

import crm
import data_source as ds

MAKS_ANTREAN = 40
POTENSI_ARTI = "Perkiraan rupiah kalau donatur dihubungi: peluang TF segmennya × rata-rata nominal donatur (VIP ×1,5). Bukan janji."


def _angka(n) -> str:
    return f"{int(round(n)):,}".replace(",", ".")


def _rp(n) -> str:
    return "Rp " + _angka(n)


def _persen(a, b) -> str:
    return "–" if not b else f"{a / b * 100:.1f}%".replace(".", ",")


def _tgl(d: dt.date) -> str:
    bln = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
    return f"{d.day} {bln[d.month - 1]} {d.year}"


@st.cache_data(ttl=300, show_spinner=False)
def _resi(isi_recap: bytes, cs_json: str, garam: str) -> pd.DataFrame:
    """RECAP → resi per donatur (nama CS diseragamkan lewat alias Kelola CS). Berat: di-cache."""
    cs = pd.read_json(io.StringIO(cs_json))
    peta = ds.peta_alias(cs)
    resi = crm.baca_recap(isi_recap, ds.angka, garam)
    resi["cs"] = resi["cs"].map(lambda n: peta.get(ds.norm(n), n))
    return resi


@st.cache_data(ttl=60, show_spinner=False)
def _follow_up(isi_fu: bytes | None) -> list:
    return crm.baca_follow_up(isi_fu)


def _profil(isi_recap: bytes, isi_fu: bytes | None, cs_json: str, garam: str, hari: dt.date, baru: tuple):
    resi = _resi(isi_recap, cs_json, garam)
    fu = list(_follow_up(isi_fu))
    # Catatan yang baru disimpan di sesi ini (sheet bisa belum terbaca ulang).
    ada = {(c.id, c.tanggal, c.hasil) for c in fu}
    fu += [crm.Catatan(*x) for x in baru if (x[0], x[1], x[3]) not in ada]
    cs = pd.read_json(io.StringIO(cs_json))
    aktif = set(cs.loc[cs["aktif"], "nama"])
    return resi, fu, crm.bangun_profil(resi, hari, fu, aktif)


def halaman_crm(cs: pd.DataFrame, rahasia, ambil_sheet):
    recap_id = rahasia("SHEET_DONASI_ID")
    crm_id = rahasia("SHEET_CRM_ID") or rahasia("SHEET_ID")
    if not recap_id:
        st.error("SHEET_DONASI_ID (sheet RECAP) belum diatur di Secrets.")
        return
    garam = str(rahasia("CRM_SALT") or crm_id or "dmf-2")
    hari = crm.hari_ini()
    baru = st.session_state.setdefault("crm_baru", [])

    with st.spinner("Membaca donatur dari RECAP…"):
        try:
            isi_recap, _ = ambil_sheet(recap_id)
            isi_fu, _ = ambil_sheet(crm_id) if crm_id else (None, None)
        except Exception as e:
            st.error(f"Gagal mengambil sheet: {e}")
            return
        resi, follow_up, semua = _profil(isi_recap, isi_fu, cs.to_json(), garam, hari, tuple(tuple(x) for x in baru))

    # Konfirmasi catat ditahan 30 detik (Streamlit bisa memuat ulang halaman beberapa kali).
    konf = st.session_state.get("crm_toast")
    if konf and (dt.datetime.now() - konf[1]).total_seconds() < 30:
        if not konf[2]:
            st.toast(konf[0], icon="✅")
            st.session_state["crm_toast"] = (konf[0], konf[1], True)
        st.success(konf[0], icon="✅")

    t_fu, t_ringkas = st.tabs(["🤝 Follow Up", "📈 Ringkasan CRM"])
    with t_fu:
        _tab_follow_up(semua, resi, follow_up, hari, crm_id, rahasia)
    with t_ringkas:
        _tab_ringkasan(semua, resi, follow_up, hari)


# =========================================================
# TAB FOLLOW UP
# =========================================================

def _tab_follow_up(semua, resi, follow_up, hari, crm_id, rahasia):
    hitung_cs = pd.Series([p.cs for p in semua]).value_counts()
    pilihan = ["Semua CS"] + hitung_cs.index.tolist()
    pilih = st.selectbox("Lihat sebagai CS", pilihan, format_func=lambda c: c if c == "Semua CS" else f"{c} ({hitung_cs[c]} donatur)", key="crm_cs")
    profil = semua if pilih == "Semua CS" else [p for p in semua if p.cs == pilih]
    if not profil:
        st.info("Belum ada donatur dengan nomor WA tercatat.")
        return

    ids = {p.id for p in profil}
    fu_saya = [c for c in follow_up if c.id in ids]
    n_fu, ok_fu, nom_fu = crm.konversi(fu_saya, resi[resi["id"].isin(ids)], hari - dt.timedelta(days=30), hari)
    perlu = [p for p in profil if p.perlu_dihubungi]
    berhenti = [p for p in profil if p.berhenti]
    ulang = sum(p.jumlah > 1 for p in profil)

    k1, k5, k2, k3, k4 = st.columns(5)
    k1.metric("Perlu dihubungi", _angka(len(perlu)))
    k5.metric("Potensi hari ini", crm.rb(sum(p.prioritas for p in perlu)), help=POTENSI_ARTI)
    k2.metric("Sudah dicatat hari ini", _angka(sum(c.tanggal == hari for c in fu_saya)))
    k3.metric(f"Donatur ulang (dari {_angka(len(profil))})", _persen(ulang, len(profil)))
    k4.metric("TF setelah follow up (30 hr)", f"{ok_fu}/{n_fu} · {crm.rb(nom_fu)}" if n_fu else "–")
    st.caption(
        "**Potensi** = perkiraan rupiah kalau donatur dihubungi (peluang TF segmennya × rata-rata nominal donatur, VIP ×1,5), bukan janji. "
        "Urutan antrean = potensi terbesar dulu. Klik **Buka WA** (draf pesan sudah terisi), kirim dari WA kamu, "
        "lalu **Catat** hasilnya supaya donatur tidak muncul lagi 7 hari. Dashboard tidak mengirim WA."
    )

    # --- Sudah berhenti TF ---
    nilai_stop = sum(p.total for p in berhenti)
    st.markdown(f"#### Sudah berhenti TF · {_angka(len(berhenti))} donatur · nilai dulu {crm.rb(nilai_stop)} · potensi balik {crm.rb(sum(p.prioritas for p in berhenti))}")
    st.caption("Berhenti = baru 1x TF dan sudah >30 hari, atau donatur ulang yang lewat 2× jarak TF biasanya. "
               "Sebab = **dugaan dari data**, kecuali “Ada alasan dari donatur” (catatan CS). Satu donatur bisa punya beberapa sebab.")
    hit_sebab = {k: sum(any(s[0] == k for s in p.sebab) for p in berhenti) for k in crm.LABEL_SEBAB}
    opsi_stop = ["semua"] + [k for k, n in hit_sebab.items() if n]
    pilih_stop = st.pills(
        "Sebab berhenti", opsi_stop, key="crm_stop", label_visibility="collapsed",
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
    st.caption(f"{_persen(len(hit_tf[1]), len(profil))} donatur baru sekali TF.")

    st.divider()
    if pilih_stop or pilih_seg or pilih_tf:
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
        st.markdown(f"#### {' · '.join(judul)} ({_angka(len(tabel))})")
        st.caption("Antrean disembunyikan selama ada pilihan di atas. Klik pilihan yang aktif lagi untuk kembali ke antrean.")
        _tabel_donatur(tabel, hari, bool(pilih_stop), pilih == "Semua CS")
    else:
        q = crm.antrean(profil, MAKS_ANTREAN)
        st.markdown(f"#### Hubungi hari ini ({len(q)}{f' dari {_angka(len(perlu))}' if len(perlu) > len(q) else ''})")
        if not q:
            st.success("Antrean hari ini sudah habis. Alhamdulillah 🙏")
        for p in q:
            _kartu(p, hari, crm_id, rahasia, pilih == "Semua CS")
        st.markdown("#### Semua donatur")
        _tabel_donatur(profil, hari, False, pilih == "Semua CS")


def _kartu(p: crm.Profil, hari, crm_id, rahasia, tampil_cs: bool):
    selesai = st.session_state.setdefault("crm_selesai", {}).get(p.id)
    with st.container(border=True):
        a, b = st.columns([3, 2])
        label = crm.INFO_SEGMEN[p.segmen][0]
        a.markdown(
            f"**:green-badge[{label}]** {':orange-badge[VIP]' if p.vip else ''} **{p.nama}** · `{crm.nomor_tampil(p.nomor)}`"
            + (f" · CS {p.cs}" if tampil_cs else "")
        )
        b.markdown(f"<div style='text-align:right;color:#7a6f8f'>TF {p.jumlah_tf}x · total {crm.rb(p.total)} · terakhir {_tgl(p.terakhir)}<br><b style='color:#e2387f'>Potensi ±{crm.rb(p.prioritas)}</b></div>", unsafe_allow_html=True)
        st.caption(p.alasan)
        if selesai:
            st.success(f"✓ Tercatat: {selesai}")
            return
        teks = crm.pesan(p, hari)
        c1, c2 = st.columns([1, 4])
        c1.link_button("💬 Buka WA", crm.tautan_wa(p.nomor, teks), type="primary", width="stretch")
        with c2.expander("Lihat / salin draf pesan"):
            st.code(teks, language=None, wrap_lines=True)
        with st.form(f"fu_{p.id}", border=False):
            f1, f2, f3 = st.columns([2, 4, 1], vertical_alignment="bottom")
            hasil = f1.selectbox("Hasil follow up", list(crm.LABEL_HASIL), format_func=crm.LABEL_HASIL.get, index=None, placeholder="Pilih hasil…")
            catatan = f2.text_input("Catatan (opsional)", max_chars=300, placeholder="mis. alasan donatur")
            if f3.form_submit_button("Catat", width="stretch"):
                if not hasil:
                    st.error("Pilih hasil follow up dulu.")
                else:
                    _catat(p, hasil, catatan, crm_id, rahasia)


def _catat(p: crm.Profil, hasil: str, catatan: str, crm_id, rahasia):
    akun = rahasia("gcp_service_account")
    if not akun or not crm_id:
        st.error("Akun layanan Google (gcp_service_account) atau SHEET_ID belum diatur, catatan tidak bisa disimpan.")
        return
    try:
        crm.simpan_follow_up(ds._sesi_sheets(dict(akun)), crm_id, p, hasil, catatan.strip(), "Dashboard DMF 2")
    except Exception as e:
        st.error(f"Gagal menyimpan ke Google Sheet: {e}")
        return
    st.session_state["crm_selesai"][p.id] = crm.LABEL_HASIL[hasil]
    st.session_state["crm_toast"] = (f"Tercatat: {p.nama} · {crm.LABEL_HASIL[hasil]}. Donatur ini keluar dari antrean selama 7 hari.", dt.datetime.now(), False)
    st.session_state["crm_baru"].append([p.id, crm.hari_ini(), p.cs, hasil, catatan.strip()])
    st.rerun()


def _tabel_donatur(profil, hari, mode_berhenti: bool, tampil_cs: bool):
    if not profil:
        st.info("Tidak ada donatur.")
        return
    baris = []
    for p in sorted(profil, key=lambda p: (-p.prioritas if mode_berhenti else -(p.prioritas if p.perlu_dihubungi else 0), -p.total)):
        r = {
            "Donatur": p.nama + (" ⭐" if p.vip else ""),
            "No. WA": crm.nomor_tampil(p.nomor),
            "Chat": crm.tautan_wa(p.nomor, crm.pesan(p, hari)),
        }
        if tampil_cs:
            r["CS"] = p.cs
        r.update({"Potensi": p.prioritas, "Sudah TF (x)": p.jumlah_tf, "Total": p.total})
        if mode_berhenti:
            r.update({
                "Berhenti (hari)": p.hari_sejak,
                "Dugaan sebab (data)": " · ".join(t for k, t in p.sebab if k != "kata_donatur"),
                "Kata donatur": p.kata_donatur or "",
                "TF terakhir": _tgl(p.terakhir), "Biasanya tiap (hari)": p.jeda,
            })
        else:
            fu = p.fu_terakhir
            r.update({
                "Rata-rata": p.rata, "TF pertama": _tgl(p.pertama), "TF terakhir": _tgl(p.terakhir), "Hari lalu": p.hari_sejak,
                "Biasanya tiap (hari)": p.jeda,
                "Status": ("Berhenti · " if p.berhenti else "") + crm.INFO_SEGMEN[p.segmen][0],
                "Program": p.program,
                "Follow up terakhir": f"{crm.LABEL_HASIL[fu.hasil]} · {_tgl(fu.tanggal)}" if fu else (p.ditahan or ""),
            })
        baris.append(r)
    df = pd.DataFrame(baris)
    df["Biasanya tiap (hari)"] = pd.to_numeric(df["Biasanya tiap (hari)"], errors="coerce").astype("Int64")
    st.dataframe(
        df, hide_index=True, width="stretch", height=min(600, 38 + 35 * len(df)),
        column_config={
            "Chat": st.column_config.LinkColumn("Chat", display_text="Buka WA"),
            "Total": st.column_config.NumberColumn(format="localized"),
            "Rata-rata": st.column_config.NumberColumn(format="localized"),
            "Potensi": st.column_config.NumberColumn("Potensi (Rp)", format="localized", help="Perkiraan rupiah kalau dihubungi: peluang TF segmen × rata-rata nominal (VIP ×1,5)."),
            "Biasanya tiap (hari)": st.column_config.NumberColumn(),
        },
    )


# =========================================================
# TAB RINGKASAN
# =========================================================

def _tab_ringkasan(profil, resi, follow_up, hari):
    if not profil:
        st.info("Belum ada donatur.")
        return
    perlu = [p for p in profil if p.perlu_dihubungi]
    berhenti = [p for p in profil if p.berhenti]
    n_fu, ok_fu, nom_fu = crm.konversi(follow_up, resi, hari - dt.timedelta(days=30), hari)
    k1, k2, k3, k5, k4 = st.columns(5)
    k5.metric("Potensi hari ini", crm.rb(sum(p.prioritas for p in perlu)), help=POTENSI_ARTI)
    k1.metric("Donatur (nomor unik)", _angka(len(profil)))
    k2.metric("Donatur ulang", _persen(sum(p.jumlah > 1 for p in profil), len(profil)))
    k3.metric("Perlu dihubungi hari ini", _angka(len(perlu)))
    k4.metric("TF setelah follow up (30 hr)", f"{ok_fu}/{n_fu} · {crm.rb(nom_fu)}" if n_fu else "–")
    st.caption("**Potensi hari ini** = perkiraan omset kalau antrean hari ini dihubungi. **Potensi kalau dihubungi** = sama, untuk semua donatur di baris itu "
               "(termasuk yang tidak masuk antrean). Rumus: peluang TF segmen × rata-rata nominal donatur (VIP ×1,5); perkiraan, bukan janji. "
               "“TF setelah follow up” = donatur yang TF lagi ≤7 hari setelah dicatat CS.")

    angka_cfg = {c: st.column_config.NumberColumn(format="localized") for c in ["Potensi balik (berhenti)", "Potensi hari ini", "Potensi kalau dihubungi", "Total donasi", "Nilai historis", "Potensi hari ini", "Nilai donasi dulu", "Donasi baru", "Donasi kembali", "Nominal setelah FU"]}

    st.markdown("#### Berapa kali sudah TF")
    rows = []
    for n in range(1, 6):
        x = [p for p in profil if (p.jumlah_tf >= 5 if n == 5 else p.jumlah_tf == n)]
        stop = sum(p.berhenti for p in x)
        rows.append({"Sudah TF": "5x atau lebih" if n == 5 else f"{n}x", "Donatur": len(x), "Porsi": _persen(len(x), len(profil)),
                     "Total donasi": sum(p.total for p in x), "Masih aktif": len(x) - stop, "Sudah berhenti": stop,
                     "Potensi hari ini": sum(p.prioritas for p in x if p.perlu_dihubungi), "Potensi kalau dihubungi": sum(p.prioritas for p in x)})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config=angka_cfg)

    st.markdown(f"#### Kenapa berhenti TF ({_angka(len(berhenti))} donatur)")
    rows = []
    for k, label in crm.LABEL_SEBAB.items():
        x = [p for p in berhenti if any(s[0] == k for s in p.sebab)]
        rows.append({"Sebab": label, "Sumber": "Catatan CS saat follow up" if k == "kata_donatur" else "Dugaan dari data",
                     "Donatur": len(x), "Dari yang berhenti": _persen(len(x), len(berhenti)), "Nilai donasi dulu": sum(p.total for p in x),
                     "Potensi kalau dihubungi": sum(p.prioritas for p in x)})
    st.dataframe(pd.DataFrame(rows).sort_values("Donatur", ascending=False), hide_index=True, width="stretch", column_config=angka_cfg)

    st.markdown("#### Segmen")
    rows = []
    for s in crm.URUT_SEGMEN:
        x = [p for p in profil if p.segmen == s]
        y = [p for p in x if p.perlu_dihubungi]
        rows.append({"Segmen": crm.INFO_SEGMEN[s][0], "Arti": crm.INFO_SEGMEN[s][1], "Donatur": len(x), "Nilai historis": sum(p.total for p in x),
                     "Perlu dihubungi": len(y), "Potensi hari ini": sum(p.prioritas for p in y)})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config=angka_cfg)

    st.markdown("#### Per CS")
    rows = []
    d7 = hari - dt.timedelta(days=6)
    for c in pd.Series([p.cs for p in profil]).value_counts().index:
        x = [p for p in profil if p.cs == c]
        ids = {p.id for p in x}
        fu = [f for f in follow_up if f.id in ids]
        n, ok, nom = crm.konversi(fu, resi[resi["id"].isin(ids)], hari - dt.timedelta(days=30), hari)
        rows.append({"CS": c, "Donatur": len(x), "Donatur ulang": _persen(sum(p.jumlah > 1 for p in x), len(x)),
                     "Perlu dihubungi": sum(p.perlu_dihubungi for p in x), "Potensi hari ini": sum(p.prioritas for p in x if p.perlu_dihubungi),
                     "Sudah berhenti": sum(p.berhenti for p in x), "Potensi balik (berhenti)": sum(p.prioritas for p in x if p.berhenti),
                     "Follow up 7 hari": sum(f.tanggal >= d7 for f in fu), "TF setelah FU (30 hr)": ok, "Nominal setelah FU": nom})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config=angka_cfg)

    st.markdown("#### Per bulan: donatur baru vs donatur kembali")
    kenal: set[str] = set()
    per: dict[str, dict] = {}
    for _, r in resi.iterrows():
        b = r["tanggal"].strftime("%Y-%m")
        m = per.setdefault(b, {"baru": 0, "nb": 0.0, "ulang": 0, "nu": 0.0})
        if r["id"] in kenal:
            m["ulang"] += 1
            m["nu"] += r["nominal"]
        else:
            kenal.add(r["id"])
            m["baru"] += 1
            m["nb"] += r["nominal"]
    bln = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
    rows = [{"Bulan": f"{bln[int(b[5:]) - 1]} {b[:4]}", "Resi donatur baru": m["baru"], "Donasi baru": m["nb"], "Resi donatur kembali": m["ulang"],
             "Donasi kembali": m["nu"], "Porsi kembali": _persen(m["nu"], m["nb"] + m["nu"])} for b, m in sorted(per.items())]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config=angka_cfg)
