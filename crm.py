"""CRM donatur DMF 2: profil, segmen, antrean follow up, sebab berhenti TF, draf pesan.

Port Python dari Panel DMF (web/lib/crm/segmen.ts + pesan.ts), aturan sama:
- Data RECAP DMF 2 Mei–Des 2026: 67% donatur hanya TF 1x; median jarak TF ke-1 → ke-2 = 20 hari
  → "jendela emas" donasi kedua 7–30 hari. Top 10% donatur = VIP (minimal 2 hari TF).
- Donatur = nomor WA (dinormalkan 62…). Pemilik donatur = CS penerima TF terakhir.
- Dashboard TIDAK mengirim WA: CS membuka chat lewat tombol "Buka WA" lalu mengirim sendiri.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import io
import re
import statistics
from dataclasses import dataclass, field
from urllib.parse import quote

import pandas as pd

# =========================================================
# KONSTANTA
# =========================================================

LABEL_HASIL = {
    "dichat": "Sudah dichat",
    "janji": "Janji donasi",
    "tidak_minat": "Belum minat",
    "nomor_mati": "Nomor tidak aktif",
    "jangan_hubungi": "Minta jangan dihubungi",
}

INFO_SEGMEN = {
    "jatuh_tempo": ("Jatuh tempo", "Donatur ulang yang sudah lewat dari jarak TF biasanya.", 0.45),
    "pengingat_jumat": ("Pengingat Jumat", "Donatur Sedekah Jumat: diingatkan Kamis/Jumat.", 0.5),
    "donasi_kedua": ("Donasi kedua", "Baru TF 1x, 7–30 hari lalu: jendela emas agar jadi donatur ulang.", 0.35),
    "terima_kasih": ("Terima kasih", "TF pertama ≤6 hari lalu: ucapkan terima kasih & doa, belum diajak lagi.", 0.1),
    "rutin_aktif": ("Rutin aktif", "Donatur ulang yang masih dalam jarak TF biasanya. Tidak perlu dikejar.", 0.0),
    "mulai_dingin": ("Mulai dingin", "31–90 hari tidak TF: sapa lembut. Yang pernah TF ulang dichat, yang baru 1x lewat broadcast.", 0.12),
    "tidur": ("Tidur", ">90 hari tidak TF: cukup lewat broadcast, bukan chat satu-satu.", 0.04),
}
URUT_SEGMEN = list(INFO_SEGMEN)

LABEL_SEBAB = {
    "kata_donatur": "Ada alasan dari donatur",
    "cs_tidak_aktif": "CS-nya sudah tidak aktif",
    "belum_difollowup": "Belum di-follow up",
    "nominal_turun": "Nominal turun sebelum berhenti",
    "jarak_melebar": "Jarak TF makin jauh",
    "sekali_coba": "Baru sekali TF",
}

JEDA_FOLLOW_UP = 7  # hari donatur tidak muncul lagi setelah dicatat
TAB_CRM = "CRM Follow Up"
KOLOM_CRM = ["Waktu (WIB)", "TANGGAL", "ID DONATUR", "NAMA DONATUR", "NAMA CS", "HASIL", "CATATAN", "DICATAT OLEH"]
WIB = dt.timezone(dt.timedelta(hours=7))


def hari_ini() -> dt.date:
    return dt.datetime.now(WIB).date()


# =========================================================
# BACA RECAP
# =========================================================

def kunci_donatur(nomor) -> str | None:
    """Normalkan nomor WA → "62812…" (luar negeri apa adanya). None jika tidak masuk akal."""
    if nomor is None or (isinstance(nomor, float) and pd.isna(nomor)):
        return None
    if isinstance(nomor, (int, float)):
        nomor = str(int(nomor))  # sel angka di xlsx: 81234567890.0
    d = re.sub(r"\D", "", str(nomor))
    if not d:
        return None
    if d.startswith("0"):
        d = "62" + d[1:]
    elif d.startswith("8"):
        d = "62" + d
    return d if 10 <= len(d) <= 15 else None


def id_donatur(nomor: str, garam: str) -> str:
    """ID samaran stabil (HMAC nomor) untuk log follow up; sama dengan Panel bila garamnya sama."""
    return "d" + hmac.new(garam.encode(), nomor.encode(), hashlib.sha256).hexdigest()[:14]


def judul_nama(n: str) -> str:
    return re.sub(r"\b\w", lambda m: m.group(0).upper(), n.lower())


def rapikan_program(p) -> str:
    t = re.sub(r"\s+", " ", str(p or "").strip().lower())
    if not t or t == "nan":
        return "Donasi"
    if t == "quran" or t.startswith("wakaf"):
        return "Wakaf Quran"
    if t == "subuh":
        return "Sedekah Subuh"
    if t == "jumat":
        return "Sedekah Jumat"
    return judul_nama(t)


def baca_recap(isi_xlsx: bytes, angka, garam: str) -> pd.DataFrame:
    """Baris RECAP → resi per donatur: tanggal, cs, nama, nomor, id, nominal, program."""
    df = pd.read_excel(io.BytesIO(isi_xlsx), sheet_name="RECAP", header=0, engine="openpyxl")
    tanggal = pd.to_datetime(df["TANGGAL"], errors="coerce", dayfirst=True)
    tanggal = tanggal.fillna(pd.to_datetime(df["Timestamp"], errors="coerce", dayfirst=True))
    nomor = df["NOMOR WA DONATUR"].map(kunci_donatur)
    hasil = pd.DataFrame({
        "urut": range(len(df)),
        "tanggal": tanggal.dt.date,
        "cs": df["NAMA CS"].fillna("").astype(str).str.strip().str.replace(r"\s+", " ", regex=True).map(judul_nama),
        "nama": df["NAMA DONATUR DENGAN SAPAAN"].fillna("").astype(str).str.strip(),
        "nomor": nomor,
        "nominal": df["NOMINAL"].map(angka).fillna(0).astype(float),
        "program": df["PROGRAM"].fillna("").astype(str),
    })
    hasil = hasil[hasil["tanggal"].notna() & hasil["nomor"].notna() & (hasil["cs"] != "")]
    hasil["id"] = hasil["nomor"].map(lambda n: id_donatur(n, garam))
    return hasil.sort_values(["tanggal", "urut"]).reset_index(drop=True)


# =========================================================
# PROFIL & SEGMEN
# =========================================================

@dataclass
class Catatan:
    id: str
    tanggal: dt.date
    cs: str
    hasil: str
    catatan: str


@dataclass
class Profil:
    id: str
    cs: str
    nama: str
    nomor: str
    jumlah: int  # hari TF berbeda
    jumlah_tf: int  # jumlah resi
    total: float
    rata: float
    nominal_terakhir: float
    pertama: dt.date
    terakhir: dt.date
    hari_sejak: int
    jeda: int | None
    program: str
    jumat: bool
    vip: bool
    segmen: str
    alasan: str
    prioritas: int
    perlu_dihubungi: bool
    ditahan: str | None
    fu_terakhir: Catatan | None
    berhenti: bool
    sebab: list = field(default_factory=list)  # [(kode, teks)]
    kata_donatur: str | None = None


def rb(n: float) -> str:
    if n <= 0:
        return "Rp0"
    if n >= 1_000_000:
        return "Rp" + f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".").replace(".", ",") + "jt"
    return f"Rp{round(n / 1000)}rb"


_JUMAT = re.compile(r"jum.?at", re.I)


def bangun_profil(resi: pd.DataFrame, hari: dt.date, follow_up: list[Catatan] | None = None,
                  cs_aktif: set[str] | None = None) -> list[Profil]:
    follow_up = follow_up or []
    fu: dict[str, list[Catatan]] = {}
    for c in follow_up:
        if c.tanggal <= hari:
            fu.setdefault(c.id, []).append(c)
    resi = resi[resi["tanggal"] <= hari]
    kolom = ["urut", "tanggal", "cs", "nama", "nomor", "nominal", "program", "id"]
    per: dict[str, list] = {}
    for r in resi[kolom].itertuples(index=False, name=None):
        per.setdefault(r[7], []).append(r)

    dasar = []
    for did, g in per.items():
        g.sort(key=lambda r: (r[1], r[0]))
        tgl_unik = sorted({r[1] for r in g})
        jarak = [(b - a).days for a, b in zip(tgl_unik, tgl_unik[1:])]
        hit: dict[str, int] = {}
        for r in g:
            k = rapikan_program(r[6])
            hit[k] = hit.get(k, 0) + 1
        program = max(hit.items(), key=lambda x: x[1])[0]  # urutan kemunculan pertama menang saat seri
        nama = next((r[3] for r in reversed(g) if r[3] and r[3].lower() != "nan"), "Hamba Allah")
        dasar.append((did, g, tgl_unik, jarak, program, nama, float(sum(r[5] for r in g))))

    totals = sorted((d[6] for d in dasar), reverse=True)
    batas_vip = totals[max(0, -(-len(totals) // 10) - 1)] if totals else float("inf")
    hk = hari.weekday()  # 3 = Kamis, 4 = Jumat

    hasil = []
    for did, g, tgl_unik, jarak, program, nama, total in dasar:
        akhir = {"tanggal": g[-1][1], "cs": g[-1][2], "nomor": g[-1][4], "nominal": g[-1][5]}
        jumlah = len(tgl_unik)
        hs = (hari - akhir["tanggal"]).days
        jeda = max(3.0, statistics.median(jarak)) if jarak else None
        jumat = any(_JUMAT.search(str(r[6] or "")) for r in g)
        vip = jumlah >= 2 and total >= batas_vip
        rata = total / len(g)
        nom_akhir = float(akhir["nominal"])

        if jumlah == 1:
            if hs <= 6:
                segmen, alasan = "terima_kasih", f"TF pertama {'hari ini' if hs == 0 else f'{hs} hari lalu'} ({rb(nom_akhir)} {program}). Ucapkan terima kasih & doa, jangan diajak TF dulu."
            elif hs <= 30:
                segmen, alasan = "donasi_kedua", f"TF pertama {hs} hari lalu ({rb(nom_akhir)} {program}). Kebanyakan donatur ulang TF lagi di hari 7–30."
            elif hs <= 90:
                segmen, alasan = "mulai_dingin", f"Baru 1x TF, sudah {hs} hari tidak ada kabar."
            else:
                segmen, alasan = "tidur", f"Baru 1x TF, {hs} hari lalu."
        else:
            tempo = max(7, round(jeda))
            batas = max(60, round(jeda * 3))
            if jumat and hk in (3, 4) and 5 <= hs <= 45:
                segmen, alasan = "pengingat_jumat", f"Donatur Sedekah Jumat ({jumlah}x, terakhir {hs} hari lalu). {'Besok' if hk == 3 else 'Hari ini'} Jumat."
            elif hs < tempo:
                segmen, alasan = "rutin_aktif", f"Biasanya TF tiap ±{round(jeda)} hari, terakhir {hs} hari lalu."
            elif hs <= batas:
                segmen, alasan = "jatuh_tempo", f"Sudah {jumlah}x TF, biasanya tiap ±{round(jeda)} hari. Sudah {hs} hari sejak terakhir ({rb(nom_akhir)} {program})."
            elif hs <= 90:
                segmen, alasan = "mulai_dingin", f"Pernah {jumlah}x TF (total {rb(total)}), sudah {hs} hari berhenti."
            else:
                segmen, alasan = "tidur", f"Pernah {jumlah}x TF (total {rb(total)}), {hs} hari lalu."
        if vip:
            alasan += " VIP: sapa personal, boleh tawarkan program wakaf yang lebih besar."

        catatan = sorted(fu.get(did, []), key=lambda c: c.tanggal)
        fu_akhir = catatan[-1] if catatan else None
        ditahan = None
        if any(c.hasil == "jangan_hubungi" for c in catatan):
            ditahan = "Minta jangan dihubungi"
        elif fu_akhir and fu_akhir.hasil == "nomor_mati" and fu_akhir.tanggal >= akhir["tanggal"]:
            ditahan = "Nomor tidak aktif"
        elif fu_akhir and fu_akhir.tanggal >= akhir["tanggal"] and (hari - fu_akhir.tanggal).days < JEDA_FOLLOW_UP:
            h = (hari - fu_akhir.tanggal).days
            ditahan = f"{LABEL_HASIL[fu_akhir.hasil]} {'hari ini' if h == 0 else f'{h} hari lalu'}"

        peluang = INFO_SEGMEN[segmen][2]
        if segmen == "terima_kasih":
            dikejar = 1 <= hs <= 3 and not fu_akhir
        elif segmen == "mulai_dingin":
            dikejar = jumlah >= 2
        else:
            dikejar = peluang >= 0.1 and segmen != "tidur"
        prioritas = round(peluang * rata * (1.5 if vip else 1) * (1 + min(jumlah, 6) * 0.05))

        # Berhenti TF & dugaan sebab (data), dipisah dari kata donatur (catatan CS).
        berhenti = hs > 30 if jumlah == 1 else hs > max(30, round(jeda * 2))
        tolak = [c for c in catatan if c.hasil in ("tidak_minat", "nomor_mati", "jangan_hubungi")]
        kata = None
        if tolak:
            t = tolak[-1]
            kata = f"{LABEL_HASIL[t.hasil]}{': ' + t.catatan if t.catatan else ''} ({t.cs}, {t.tanggal:%d/%m})"
        sebab = []
        if berhenti:
            if kata:
                sebab.append(("kata_donatur", kata))
            if cs_aktif is not None and akhir["cs"] not in cs_aktif:
                sebab.append(("cs_tidak_aktif", f"CS {akhir['cs']} sudah tidak aktif"))
            if not any(c.tanggal >= akhir["tanggal"] for c in catatan):
                sebab.append(("belum_difollowup", "Belum di-follow up"))
            if len(g) >= 2:
                sebelum = sum(r[5] for r in g[:-1]) / (len(g) - 1)
                if 0 < nom_akhir < sebelum * 0.7:
                    sebab.append(("nominal_turun", f"Nominal turun ({rb(nom_akhir)}, biasanya {rb(sebelum)})"))
            if len(jarak) >= 2:
                lalu = statistics.median(jarak[:-1])
                if jarak[-1] > max(lalu * 1.5, lalu + 7):
                    sebab.append(("jarak_melebar", f"Jarak makin jauh ({jarak[-1]} hr, biasanya ±{round(lalu)})"))
            if jumlah == 1:
                sebab.append(("sekali_coba", "Baru 1x TF"))

        hasil.append(Profil(
            id=did, cs=akhir["cs"], nama=nama, nomor=akhir["nomor"], jumlah=jumlah, jumlah_tf=len(g), total=total,
            rata=round(rata), nominal_terakhir=nom_akhir, pertama=tgl_unik[0], terakhir=akhir["tanggal"], hari_sejak=hs,
            jeda=None if jeda is None else round(jeda), program=program, jumat=bool(jumat), vip=vip, segmen=segmen,
            alasan=alasan, prioritas=prioritas, perlu_dihubungi=dikejar and not ditahan, ditahan=ditahan,
            fu_terakhir=fu_akhir, berhenti=berhenti, sebab=sebab, kata_donatur=kata,
        ))
    return hasil


def antrean(profil: list[Profil], maks: int = 40) -> list[Profil]:
    return sorted((p for p in profil if p.perlu_dihubungi), key=lambda p: -p.prioritas)[:maks]


def konversi(follow_up: list[Catatan], resi: pd.DataFrame, dari: dt.date, sampai: dt.date, jendela: int = 7):
    """Follow up yang diikuti TF dari donatur yang sama ≤7 hari: (jumlah FU, berhasil, nominal)."""
    per = {k: g for k, g in resi.groupby("id")}
    dipakai: set[int] = set()
    n = berhasil = 0
    nominal = 0.0
    for c in sorted(follow_up, key=lambda c: c.tanggal):
        if not (dari <= c.tanggal <= sampai) or c.hasil in ("nomor_mati", "jangan_hubungi"):
            continue
        n += 1
        g = per.get(c.id)
        if g is None:
            continue
        cocok = g[(g["tanggal"] >= c.tanggal) & g["tanggal"].map(lambda t: (t - c.tanggal).days <= jendela) & ~g["urut"].isin(dipakai)]
        if len(cocok):
            berhasil += 1
            dipakai.update(cocok["urut"].tolist())
            nominal += float(cocok["nominal"].sum())
    return n, berhasil, nominal


# =========================================================
# PESAN WA
# =========================================================

_SAPAAN = re.compile(r"^(bapak|ibu|bu|pak|bpk|mas|mbak|mba|kak|kakak|umi|ummi|abi|abah|ustadz|ustad|ust|ustadzah|hj\.?|h\.?|haji|hajjah|sdr\.?|sdri\.?|tn\.?|ny\.?|nyonya|bunda|ayah|teh|teteh|a|aa|akhi|ukhti|om|tante)\s+", re.I)


def nama_panggilan(nama: str) -> str:
    n = re.sub(r"\s+", " ", str(nama or "").strip())
    for _ in range(3):
        if _SAPAAN.match(n):
            n = _SAPAAN.sub("", n, count=1)
    if not n or re.search(r"hamba\s*allah|^nn$|^-$|anonim", n, re.I):
        return ""
    depan = re.sub(r"[^\w'-]", "", n.split(" ")[0])
    depan = re.sub(r"\d", "", depan)
    return depan[:1].upper() + depan[1:].lower() if depan else ""


def pesan(p: Profil, hari: dt.date) -> str:
    kak = f"Kak {nama_panggilan(p.nama)}" if nama_panggilan(p.nama) else "Kak"
    salam = f"Assalamu'alaikum {kak} 🙏"
    program = "program santri" if p.program == "Donasi" else p.program
    s = p.segmen
    if s == "terima_kasih":
        return (f"{salam}\n\nTerima kasih banyak sudah ikut {program} kemarin. Amanah {kak} insyaallah kami sampaikan untuk santri penghafal Al-Qur'an di pondok.\n\n"
                f"Semoga Allah balas dengan pahala yang terus mengalir, dilapangkan rezekinya, dan diberi kesehatan untuk {kak} sekeluarga. Aamiin 🤲")
    if s == "donasi_kedua":
        return (f"{salam}\nSemoga sehat selalu ya {kak}.\n\nAlhamdulillah, {program} yang {kak} ikuti kemarin sangat membantu santri-santri kami belajar dan menghafal Al-Qur'an. "
                f"Doa santri insyaallah terus mengalir untuk {kak}.\n\nHari ini kami buka lagi kesempatan {program}. Kalau {kak} berkenan ikut lagi, berapa pun nominalnya sangat berarti 🙏\n\n"
                f"Boleh saya kirimkan info rekeningnya, {kak}?")
    if s == "jatuh_tempo":
        return (f"{salam}\nSemoga {kak} sekeluarga dalam lindungan Allah.\n\nTerima kasih sudah istiqomah membersamai santri lewat {program} 🤲 Insyaallah pahalanya terus mengalir.\n\n"
                f"Kalau {kak} berkenan ikut lagi pekan ini, saya bantu kirimkan info rekeningnya ya. Jazakallahu khairan 🙏")
    if s == "pengingat_jumat":
        besok = hari.weekday() == 3
        return (f"{salam}\n\n{'Besok sudah Jumat lagi' if besok else 'Alhamdulillah, Jumat berkah'} {kak}. Sedekah di hari Jumat insyaallah pahalanya berlipat 🤲\n\n"
                f"Mau ikut Sedekah Jumat lagi untuk santri penghafal Al-Qur'an{' besok' if besok else ' hari ini'}, {kak}? Nanti saya kirimkan rekeningnya 🙏")
    if s == "mulai_dingin":
        return (f"{salam}\nLama tidak berkabar, semoga {kak} sehat dan lancar urusannya.\n\nSantri-santri di pondok insyaallah masih terus mendoakan para donatur, termasuk {kak}. "
                f"Terima kasih sudah pernah membersamai lewat {program} 🤲\n\nKalau ada hajat atau doa khusus, {kak} boleh titipkan, nanti kami sampaikan ke santri untuk didoakan bersama.")
    if s == "tidur":
        return (f"{salam}\n\nSemoga {kak} sekeluarga selalu dalam lindungan Allah. Santri di pondok insyaallah terus mendoakan para donatur yang pernah membersamai, termasuk {kak} 🤲\n\n"
                f"Kalau {kak} ingin ikut lagi, kabari saya saja ya.")
    return f"{salam}\n\nTerima kasih sudah istiqomah membersamai santri penghafal Al-Qur'an 🤲 Semoga Allah balas dengan kebaikan berlipat."


def nomor_tampil(n: str | None) -> str:
    if not n:
        return ""
    return "0" + n[2:] if n.startswith("62") else "+" + n


def tautan_wa(n: str | None, teks: str = "") -> str | None:
    if not n:
        return None
    return f"https://wa.me/{n}" + (f"?text={quote(teks)}" if teks else "")


# =========================================================
# LOG FOLLOW UP (Google Sheet, tab "CRM Follow Up")
# =========================================================

def baca_follow_up(isi_xlsx: bytes | None) -> list[Catatan]:
    if not isi_xlsx:
        return []
    try:
        df = pd.read_excel(io.BytesIO(isi_xlsx), sheet_name=TAB_CRM, header=0, engine="openpyxl", dtype=str)
    except ValueError:  # tab belum ada
        return []
    label_ke_kode = {v.lower(): k for k, v in LABEL_HASIL.items()}
    hasil = []
    for _, r in df.iterrows():
        kode = label_ke_kode.get(str(r.get("HASIL", "")).strip().lower())
        tgl = pd.to_datetime(r.get("TANGGAL"), errors="coerce")
        if not kode or pd.isna(tgl) or not str(r.get("ID DONATUR", "")).startswith("d"):
            continue
        cat = r.get("CATATAN")
        hasil.append(Catatan(str(r["ID DONATUR"]), tgl.date(), str(r.get("NAMA CS", "")), kode, "" if pd.isna(cat) else str(cat)))
    return hasil


def simpan_follow_up(sesi, sheet_id: str, p: Profil, hasil: str, catatan: str, oleh: str) -> None:
    """Tambah 1 baris ke tab "CRM Follow Up" (dibuat otomatis). `sesi` = AuthorizedSession scope spreadsheets."""
    base = f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}"
    info = sesi.get(base, params={"fields": "sheets.properties.title"}, timeout=60)
    info.raise_for_status()
    if TAB_CRM not in [s["properties"]["title"] for s in info.json().get("sheets", [])]:
        sesi.post(f"{base}:batchUpdate", json={"requests": [{"addSheet": {"properties": {"title": TAB_CRM, "gridProperties": {"frozenRowCount": 1}}}}]}, timeout=60).raise_for_status()
        sesi.put(f"{base}/values/'{TAB_CRM}'!A1:H1", params={"valueInputOption": "RAW"}, json={"values": [KOLOM_CRM]}, timeout=60).raise_for_status()
    sekarang = dt.datetime.now(WIB)
    baris = [sekarang.strftime("%Y-%m-%d %H:%M"), sekarang.strftime("%Y-%m-%d"), p.id, p.nama, p.cs, LABEL_HASIL[hasil], catatan[:300], oleh]
    sesi.post(f"{base}/values/'{TAB_CRM}'!A:H:append", params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"}, json={"values": [baris]}, timeout=60).raise_for_status()
