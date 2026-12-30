import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
import re
import os
import sqlite3
import json
from datetime import datetime
import gspread
from google.oauth2.service_account import Credentials
from dotenv import load_dotenv
from google import genai
from PIL import Image

load_dotenv()
TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
GEMINI_KEY = os.getenv('GEMINI_API_KEY')

bot = telebot.TeleBot(TOKEN)
client = genai.Client(api_key=GEMINI_KEY)

# --- DATABASE & STATE TRACKING ---
user_states = {}
temp_data = {} 

def init_db():
    conn = sqlite3.connect('database_bot.db')
    cursor = conn.cursor()
    cursor.execute('CREATE TABLE IF NOT EXISTS user_sheets (user_id INTEGER PRIMARY KEY, spreadsheet_id TEXT)')
    conn.commit()
    conn.close()

init_db()

def simpan_link_user(user_id, spreadsheet_id):
    conn = sqlite3.connect('database_bot.db')
    cursor = conn.cursor()
    cursor.execute('REPLACE INTO user_sheets (user_id, spreadsheet_id) VALUES (?, ?)', (user_id, spreadsheet_id))
    conn.commit()
    conn.close()

def ambil_link_user(user_id):
    conn = sqlite3.connect('database_bot.db')
    cursor = conn.cursor()
    cursor.execute('SELECT spreadsheet_id FROM user_sheets WHERE user_id = ?', (user_id,))
    result = cursor.fetchone()
    conn.close()
    return result[0] if result else None

# --- KONEKSI GOOGLE SHEETS AMAN (LOKAL & RENDER) ---
SCOPES = ['https://www.googleapis.com/auth/spreadsheets', 'https://www.googleapis.com/auth/drive']
try:
    google_creds_json = os.getenv("GOOGLE_CREDENTIALS_JSON", "").strip()
    if google_creds_json:
        creds_dict = json.loads(google_creds_json)
        creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
        gc = gspread.authorize(creds)
    else:
        gc = gspread.service_account(filename='credentials.json')
    print("Google Sheets API Connected.")
except Exception as e:
    print(f"Google API Error: {e}")

# --- GOOGLE SHEETS HELPERS (DENGAN KOLOM CASH & CASHLESS TERPISAH) ---
def catat_ke_sheets(spreadsheet_id, keterangan, nominal, is_pemasukan, tipe_dompet, kategori="Umum", tanggal_custom=None):
    try:
        sh = gc.open_by_key(spreadsheet_id)
        worksheet = sh.worksheet("Data")
        tanggal_str = tanggal_custom.strftime("%Y-%m-%d %H:%M") if tanggal_custom else datetime.now().strftime("%Y-%m-%d %H:%M")
        
        pemasukan = nominal if is_pemasukan else ""
        pengeluaran = "" if is_pemasukan else nominal

        # Kolom Data: A:Tanggal, B:Keterangan, C:Kategori, D:Pemasukan, E:Pengeluaran, F:Dompet, G:Saldo Cash, H:Saldo Cashless, I:Saldo Total
        all_rows = worksheet.get_all_values()
        baris_sekarang = len(all_rows) + 1
        
        if baris_sekarang == 2:
            rumus_saldo_cash = f'=IF(F2="Cash"; IF(ISBLANK(D2); -E2; D2); 0)'
            rumus_saldo_cashless = f'=IF(F2="Cashless"; IF(ISBLANK(D2); -E2; D2); 0)'
            rumus_saldo_total = f'=G2 + H2'
        else:
            prev_row = baris_sekarang - 1
            rumus_saldo_cash = f'=G{prev_row} + IF(F{baris_sekarang}="Cash"; N(D{baris_sekarang}) - N(E{baris_sekarang}); 0)'
            rumus_saldo_cashless = f'=H{prev_row} + IF(F{baris_sekarang}="Cashless"; N(D{baris_sekarang}) - N(E{baris_sekarang}); 0)'
            rumus_saldo_total = f'=G{baris_sekarang} + H{baris_sekarang}'

        row_data = [
            tanggal_str, 
            keterangan, 
            kategori, 
            pemasukan, 
            pengeluaran, 
            tipe_dompet, 
            rumus_saldo_cash, 
            rumus_saldo_cashless, 
            rumus_saldo_total
        ]
        
        worksheet.append_row(row_data, value_input_option='USER_ENTERED')
        return True
    except Exception as e:
        print(f"Error catat: {e}")
        return False

def catat_ke_sheets_multi(spreadsheet_id, daftar_item, is_pemasukan, tipe_dompet, kategori, tanggal_custom=None):
    """Catat beberapa baris transaksi sekaligus (dipakai untuk pengeluaran yang diuraikan per item).
    daftar_item: list of (keterangan, nominal). Semua item pakai dompet/kategori/tanggal yang sama."""
    try:
        sh = gc.open_by_key(spreadsheet_id)
        worksheet = sh.worksheet("Data")
        tanggal_str = tanggal_custom.strftime("%Y-%m-%d %H:%M") if tanggal_custom else datetime.now().strftime("%Y-%m-%d %H:%M")

        all_rows = worksheet.get_all_values()
        baris_mulai = len(all_rows) + 1

        rows_to_append = []
        for i, (keterangan, nominal) in enumerate(daftar_item):
            baris_sekarang = baris_mulai + i
            pemasukan = nominal if is_pemasukan else ""
            pengeluaran = "" if is_pemasukan else nominal

            if baris_sekarang == 2:
                rumus_saldo_cash = f'=IF(F2="Cash"; IF(ISBLANK(D2); -E2; D2); 0)'
                rumus_saldo_cashless = f'=IF(F2="Cashless"; IF(ISBLANK(D2); -E2; D2); 0)'
            else:
                prev_row = baris_sekarang - 1
                rumus_saldo_cash = f'=G{prev_row} + IF(F{baris_sekarang}="Cash"; N(D{baris_sekarang}) - N(E{baris_sekarang}); 0)'
                rumus_saldo_cashless = f'=H{prev_row} + IF(F{baris_sekarang}="Cashless"; N(D{baris_sekarang}) - N(E{baris_sekarang}); 0)'
            rumus_saldo_total = f'=G{baris_sekarang} + H{baris_sekarang}'

            rows_to_append.append([
                tanggal_str, keterangan, kategori, pemasukan, pengeluaran, tipe_dompet,
                rumus_saldo_cash, rumus_saldo_cashless, rumus_saldo_total
            ])

        worksheet.append_rows(rows_to_append, value_input_option='USER_ENTERED')
        return True
    except Exception as e:
        print(f"Error catat multi: {e}")
        return False

def ekstrak_tanggal_manual(teks):
    """Coba ekstrak tanggal manual dari akhir/mana pun di teks (format YYYY-MM-DD, atau
    DD-MM-YYYY / DD/MM/YYYY ala Indonesia). Return (datetime_or_None, teks_tanpa_tanggal).
    Kalau tidak ketemu / bukan tanggal valid, return (None, teks_asli) - nanti default ke waktu sekarang.
    Jam tetap memakai jam saat ini (bukan 00:00) supaya urutan antar transaksi di hari yang sama masih rapi."""
    now = datetime.now()

    m = re.search(r'\b(\d{4})-(\d{1,2})-(\d{1,2})\b', teks)
    if m:
        try:
            tgl = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), now.hour, now.minute)
            sisa_teks = (teks[:m.start()] + teks[m.end():]).strip()
            return tgl, sisa_teks
        except ValueError:
            pass

    m = re.search(r'\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b', teks)
    if m:
        try:
            tgl = datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)), now.hour, now.minute)
            sisa_teks = (teks[:m.start()] + teks[m.end():]).strip()
            return tgl, sisa_teks
        except ValueError:
            pass

    return None, teks

def parse_tanggal_ai(hasil_ai):
    """Parse field 'TANGGAL: YYYY-MM-DD' dari respons AI (dipakai kalau caption foto
    tidak berisi tanggal manual, sebagai fallback AI coba baca tanggal dari gambar).
    Return datetime (pakai jam sekarang) atau None kalau tidak ada/tidak valid."""
    m = re.search(r'TANGGAL:\s*(\d{4})-(\d{1,2})-(\d{1,2})', hasil_ai)
    if m:
        try:
            now = datetime.now()
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), now.hour, now.minute)
        except ValueError:
            return None
    return None

def parse_daftar_item(teks):
    """Parse teks multi-baris 'nama - harga' (boleh pakai ':' atau spasi) jadi list (nama, harga).
    Baris yang gagal diparse (tidak ada angka jelas di akhir) dilewati."""
    hasil = []
    for baris in teks.strip().split('\n'):
        baris = baris.strip()
        if not baris:
            continue
        m = re.match(r'^(.*?)[\-:]\s*([\d\.]+)\s*$', baris)
        if not m:
            m = re.match(r'^(.*?)\s+([\d\.]+)\s*$', baris)
        if m:
            nama_item = m.group(1).strip(" -:*•").strip()
            try:
                harga = float(m.group(2).replace('.', ''))
            except ValueError:
                continue
            if nama_item and harga > 0:
                hasil.append((nama_item, harga))
    return hasil

def parse_angka_sheet(nilai):
    """Parse angka dari sel Google Sheets menjadi float.
    Konsisten dengan parsing input user di handle_text (asumsi format Indonesia:
    titik = pemisah ribuan). Membersihkan titik DAN koma agar tidak salah baca
    kalau sel suatu saat terformat dengan pemisah ribuan (mis. "500.000")."""
    if nilai is None:
        return 0.0
    nilai_str = str(nilai).replace('.', '').replace(',', '').strip()
    try:
        return float(nilai_str) if nilai_str else 0.0
    except ValueError:
        return 0.0

def ambil_saldo_terakhir(spreadsheet_id, tipe_dompet):
    try:
        sh = gc.open_by_key(spreadsheet_id)
        worksheet = sh.worksheet("Data")
        all_values = worksheet.get_all_values()
        if len(all_values) <= 1:
            return 0.0 
        
        baris_terakhir = all_values[-1]
        # Kolom G (index 6) untuk Cash, Kolom H (index 7) untuk Cashless
        idx = 6 if tipe_dompet == "Cash" else 7
        return parse_angka_sheet(baris_terakhir[idx])
    except Exception as e:
        print(f"Gagal ambil saldo: {e}")
        return 0.0

# --- HELPER: BUKU UTANG & PIUTANG ---
def catat_utang_piutang_baru(spreadsheet_id, nama, jenis, nominal, tanggal_custom=None):
    """Menambah baris BARU (terpisah) di tab 'Utang Piutang'.
    jenis: 'Utang' (kita berhutang) atau 'Piutang' (kita ngutangin orang lain)."""
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sheet = sh.worksheet("Utang Piutang")
    except Exception as e:
        print(f"Tab Utang Piutang tidak ditemukan: {e}")
        return False

    tanggal_str = tanggal_custom.strftime("%Y-%m-%d %H:%M") if tanggal_custom else datetime.now().strftime("%Y-%m-%d %H:%M")
    # Simpan sebagai integer (bukan float) agar tidak pernah muncul ".0" di sheet,
    # yang bisa salah terbaca sebagai pemisah ribuan oleh parse_angka_sheet nanti.
    row_data = [tanggal_str, nama, jenis, int(round(nominal)), 0, "Belum Lunas"]
    try:
        sheet.append_row(row_data, value_input_option='USER_ENTERED')
        return True
    except Exception as e:
        print(f"Gagal catat utang/piutang baru: {e}")
        return False

def tambah_jumlah_utang_piutang(spreadsheet_id, row_idx, nominal_tambahan):
    """Menambahkan nominal ke kolom 'Jumlah Awal' baris yang sudah ada
    (dipakai saat user pilih 'tambahan ke yang lama', bukan baris baru)."""
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sheet = sh.worksheet("Utang Piutang")
        row = sheet.row_values(row_idx)
        jumlah_awal_lama = parse_angka_sheet(row[3] if len(row) > 3 else 0)
        jumlah_awal_baru = int(round(jumlah_awal_lama + nominal_tambahan))
        sheet.update(f"D{row_idx}", [[jumlah_awal_baru]], value_input_option='USER_ENTERED')
        return True
    except Exception as e:
        print(f"Gagal menambah jumlah utang/piutang: {e}")
        return False

def cari_semua_baris_utang_piutang(sheet, nama, jenis):
    """Cari SEMUA baris yang namanya cocok (persis, tanpa memandang huruf besar/kecil),
    jenisnya sama, dan statusnya belum lunas. Return list nomor baris (1-based), urut dari yang paling lama."""
    all_values = sheet.get_all_values()
    nama_cari = nama.strip().lower()
    hasil = []
    for idx, row in enumerate(all_values[1:], start=2):  # skip header baris 1
        if len(row) < 6:
            continue
        row_nama = row[1].strip().lower()
        row_jenis = row[2].strip()
        row_status = row[5].strip()
        if row_nama == nama_cari and row_jenis == jenis and row_status != "Lunas":
            hasil.append(idx)
    return hasil

def cari_baris_utang_piutang(sheet, nama, jenis):
    """Cari baris PERTAMA yang cocok & belum lunas. Return nomor baris (1-based) atau None."""
    hasil = cari_semua_baris_utang_piutang(sheet, nama, jenis)
    return hasil[0] if hasil else None

def bayar_utang_piutang_by_row(spreadsheet_id, row_idx, nominal):
    """Menambahkan pembayaran ke baris utang/piutang TERTENTU (kolom 'Telah Dibayar'),
    lalu update status jadi 'Lunas' kalau sudah terbayar penuh."""
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sheet = sh.worksheet("Utang Piutang")
        row = sheet.row_values(row_idx)
        jumlah_awal = parse_angka_sheet(row[3] if len(row) > 3 else 0)
        telah_dibayar_lama = parse_angka_sheet(row[4] if len(row) > 4 else 0)
        telah_dibayar_baru = int(round(telah_dibayar_lama + nominal))
        status_baru = "Lunas" if telah_dibayar_baru >= jumlah_awal else "Belum Lunas"
        sheet.update(f"E{row_idx}:F{row_idx}", [[telah_dibayar_baru, status_baru]], value_input_option='USER_ENTERED')
        return True
    except Exception as e:
        print(f"Gagal update pembayaran utang/piutang: {e}")
        return False

def ambil_ringkasan_utang_piutang(spreadsheet_id):
    """Ambil ringkasan tab 'Utang Piutang': total & rincian sisa per orang (hanya yang belum lunas).
    Baris dengan nama sama & jenis sama digabung (dijumlah) di rincian, mis. beberapa tagihan
    Paylater bulan berbeda akan tampil sebagai satu baris total per nama."""
    hasil = {'total_utang': 0, 'total_piutang': 0, 'detail_utang': {}, 'detail_piutang': {}}
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sheet = sh.worksheet("Utang Piutang")
    except Exception:
        return hasil  # tab belum ada (mis. saat /setlink pilih "Tidak") -> anggap semua 0

    try:
        all_values = sheet.get_all_values()
    except Exception as e:
        print(f"Gagal ambil data Utang Piutang: {e}")
        return hasil

    for row in all_values[1:]:  # skip header
        if len(row) < 6:
            continue
        nama, jenis, status = row[1].strip(), row[2].strip(), row[5].strip()
        if not nama or status == "Lunas":
            continue
        sisa = parse_angka_sheet(row[3]) - parse_angka_sheet(row[4])
        if sisa <= 0:
            continue
        if jenis == "Utang":
            hasil['total_utang'] += sisa
            hasil['detail_utang'][nama] = hasil['detail_utang'].get(nama, 0) + sisa
        elif jenis == "Piutang":
            hasil['total_piutang'] += sisa
            hasil['detail_piutang'][nama] = hasil['detail_piutang'].get(nama, 0) + sisa

    return hasil

def ekstrak_nama_utang(keterangan_bersih):
    """Ekstrak nama orang dari keterangan yang sudah dibersihkan angka & metode bayar,
    dengan membuang kata-kata umum seputar utang/piutang. Heuristik sederhana berbasis
    kata kunci - bisa meleset untuk kalimat yang tidak mengikuti pola contoh di /help."""
    filler = r'\b(utang|piutang|ngutangin|bayar|terima|lunasi|pinjam(?:an)?|kasih|ke|dari|pelunasan)\b'
    nama = re.sub(filler, '', keterangan_bersih, flags=re.IGNORECASE)
    nama = re.sub(r'\s+', ' ', nama).strip()
    return nama if nama else "Tanpa Nama"

# --- HELPER: KAS (uang kas terpisah dari saldo pribadi) ---
def cek_sheet_ada(spreadsheet_id, nama_sheet):
    """Cek apakah sebuah worksheet dengan nama tertentu sudah ada di spreadsheet."""
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sh.worksheet(nama_sheet)
        return True
    except Exception:
        return False

def ekstrak_nama_kas(keterangan_bersih):
    """Ekstrak nama pembayar kas dari keterangan yang sudah dibersihkan angka & metode bayar,
    membuang kata-kata umum seputar kas. Heuristik sederhana, sama polanya seperti utang/piutang."""
    filler = r'\b(bayar|kas|uang|iuran|setor(?:an)?)\b'
    nama = re.sub(filler, '', keterangan_bersih, flags=re.IGNORECASE)
    nama = re.sub(r'\s+', ' ', nama).strip()
    return nama if nama else "Tanpa Nama"

def catat_ke_kas(spreadsheet_id, nama, jenis, nominal, keterangan="", tanggal_custom=None):
    """Tambah baris baru ke tab 'Kas'. jenis: 'Masuk' (kas diterima) atau 'Keluar' (kas dipakai).
    Tanggal sengaja ditulis RAW (teks polos, bukan USER_ENTERED) supaya tidak berubah jadi
    nilai tanggal asli oleh Google Sheets - biar gampang & konsisten dibaca ulang oleh Python
    maupun formula Dashboard (pelajaran dari bug 'Ringkasan Per Bulan' di tab Data sebelumnya)."""
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sheet = sh.worksheet("Kas")
    except Exception as e:
        print(f"Tab Kas tidak ditemukan: {e}")
        return False
    tanggal_str = tanggal_custom.strftime("%Y-%m-%d %H:%M") if tanggal_custom else datetime.now().strftime("%Y-%m-%d %H:%M")
    row_data = [tanggal_str, nama, jenis, int(round(nominal)), keterangan]
    try:
        sheet.append_row(row_data, value_input_option='RAW')
        return True
    except Exception as e:
        print(f"Gagal catat ke Kas: {e}")
        return False

def catat_ke_kas_multi(spreadsheet_id, daftar_item, jenis, tanggal_custom=None):
    """Catat beberapa baris ke tab Kas sekaligus (dipakai untuk kas keluar yang diuraikan per item).
    daftar_item: list of (keterangan, nominal). Nama dikosongkan karena kas keluar bukan soal
    'siapa', tapi 'buat apa' - deskripsinya disimpan di kolom Keterangan."""
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sheet = sh.worksheet("Kas")
    except Exception as e:
        print(f"Tab Kas tidak ditemukan: {e}")
        return False
    tanggal_str = tanggal_custom.strftime("%Y-%m-%d %H:%M") if tanggal_custom else datetime.now().strftime("%Y-%m-%d %H:%M")
    rows_to_append = [[tanggal_str, "", jenis, int(round(nominal)), keterangan] for keterangan, nominal in daftar_item]
    try:
        sheet.append_rows(rows_to_append, value_input_option='RAW')
        return True
    except Exception as e:
        print(f"Gagal catat multi ke Kas: {e}")
        return False

def ambil_ringkasan_kas(spreadsheet_id):
    """Ambil ringkasan tab 'Kas': total sepanjang waktu, total bulan ini, dan rincian
    per nama untuk pemasukan (Masuk) bulan ini - dipakai oleh /ceksaldokas."""
    hasil = {'total_masuk': 0, 'total_keluar': 0, 'bulan_masuk': 0, 'bulan_keluar': 0, 'detail_bulan_ini': {}}
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sheet = sh.worksheet("Kas")
    except Exception:
        return hasil

    try:
        all_values = sheet.get_all_values()
    except Exception as e:
        print(f"Gagal ambil data Kas: {e}")
        return hasil

    bulan_ini_str = datetime.now().strftime("%Y-%m")

    for row in all_values[1:]:  # skip header
        if len(row) < 4:
            continue
        tanggal_str, nama, jenis = row[0].strip(), row[1].strip(), row[2].strip()
        jumlah = parse_angka_sheet(row[3])

        if jenis == "Masuk":
            hasil['total_masuk'] += jumlah
        elif jenis == "Keluar":
            hasil['total_keluar'] += jumlah

        if tanggal_str[:7] == bulan_ini_str:
            if jenis == "Masuk":
                hasil['bulan_masuk'] += jumlah
                if nama:
                    hasil['detail_bulan_ini'][nama] = hasil['detail_bulan_ini'].get(nama, 0) + jumlah
            elif jenis == "Keluar":
                hasil['bulan_keluar'] += jumlah

    return hasil

# --- HELPER: SETUP SHEET & DASHBOARD (dipakai /setlink, /setutangpiutang, /setkas) ---
def pastikan_sheet_data(sh):
    """Pastikan tab 'Data' ada beserta header/format-nya, buat kalau belum. Return worksheet object."""
    try:
        worksheet = sh.worksheet("Data")
    except gspread.exceptions.WorksheetNotFound:
        worksheet = sh.add_worksheet(title="Data", rows="100", cols="10")
        header_data = [['Tanggal', 'Keterangan', 'Kategori', 'Pemasukan', 'Pengeluaran', 'Dompet', 'Saldo Cash', 'Saldo Cashless', 'Saldo Total']]
        worksheet.update(values=header_data, range_name='A1:I1')
        worksheet.format("A1:I1", {
            "backgroundColor": {"red": 0.1, "green": 0.4, "blue": 0.7},
            "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}},
            "horizontalAlignment": "CENTER"
        })
        worksheet.freeze(rows=1)
        worksheet.columns_auto_resize(0, 9)
    return worksheet

def pastikan_sheet_utang_piutang(sh):
    """Pastikan tab 'Utang Piutang' ada beserta header/format-nya, buat kalau belum."""
    try:
        utang_tab = sh.worksheet("Utang Piutang")
    except gspread.exceptions.WorksheetNotFound:
        utang_tab = sh.add_worksheet(title="Utang Piutang", rows="50", cols="8")
        header_utang = [['Tanggal', 'Nama / Keterangan', 'Jenis (Utang/Piutang)', 'Jumlah Awal', 'Telah Dibayar', 'Status']]
        utang_tab.update(values=header_utang, range_name='A1:F1')
        utang_tab.format("A1:F1", {
            "backgroundColor": {"red": 0.9, "green": 0.6, "blue": 0.1},
            "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}},
            "horizontalAlignment": "CENTER"
        })
        utang_tab.freeze(rows=1)
        utang_tab.columns_auto_resize(0, 6)
    return utang_tab

def pastikan_sheet_kas(sh):
    """Pastikan tab 'Kas' ada beserta header/format-nya, buat kalau belum. Kas dirancang
    terpisah TOTAL dari Data/saldo pribadi (sesuai keputusan desain) - tidak ada kolom
    Dompet/Saldo Cash-Cashless di sini."""
    try:
        kas_tab = sh.worksheet("Kas")
    except gspread.exceptions.WorksheetNotFound:
        kas_tab = sh.add_worksheet(title="Kas", rows="100", cols="6")
        header_kas = [['Tanggal', 'Nama', 'Jenis (Masuk/Keluar)', 'Jumlah', 'Keterangan']]
        kas_tab.update(values=header_kas, range_name='A1:E1')
        kas_tab.format("A1:E1", {
            "backgroundColor": {"red": 0.2, "green": 0.55, "blue": 0.3},
            "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}},
            "horizontalAlignment": "CENTER"
        })
        kas_tab.freeze(rows=1)
        kas_tab.columns_auto_resize(0, 5)
    return kas_tab

def bangun_dashboard(spreadsheet_id):
    """Membangun ULANG tab Dashboard dari nol, mendeteksi otomatis sheet opsional mana yang
    sudah aktif (Utang Piutang, Kas) lalu menyesuaikan isinya. Dipanggil ulang setiap kali
    /setlink, /setutangpiutang, atau /setkas dijalankan, supaya Dashboard selalu konsisten
    dengan sheet yang benar-benar ada - tidak perlu tracking state terpisah.

    LAYOUT: dua kolom blok yang berjalan sejajar dari atas ke bawah, biar rapi & muat di
    lebar A-I (tidak perlu geser ke kanan):
      Kolom A-D: Dashboard Utama -> Buku Utang & Piutang -> Ringkasan Per Bulan (TUMBUH)
      Kolom F-I: Ringkasan Kategori -> Ringkasan Kas -> Ringkasan Kas Per Bulan (TUMBUH)
    'Ringkasan Per Bulan' & 'Ringkasan Kas Per Bulan' otomatis nambah baris sendiri tiap ada
    bulan baru (array formula SORT+UNIQUE+FILTER). Keduanya ditaruh di BARIS PALING BAWAH
    masing-masing kolom, jadi mau tumbuh berapa baris pun tidak akan pernah nabrak section
    lain (karena tidak ada apa-apa lagi di bawahnya, dan kolom A-D vs F-I saling terpisah)."""
    sh = gc.open_by_key(spreadsheet_id)
    worksheet = pastikan_sheet_data(sh)

    try:
        sh.worksheet("Utang Piutang")
        include_utang = True
    except gspread.exceptions.WorksheetNotFound:
        include_utang = False

    try:
        sh.worksheet("Kas")
        include_kas = True
    except gspread.exceptions.WorksheetNotFound:
        include_kas = False

    try:
        dash = sh.worksheet("Dashboard")
        if dash.row_count < 300 or dash.col_count < 9:
            dash.resize(rows=max(dash.row_count, 300), cols=max(dash.col_count, 9))
    except gspread.exceptions.WorksheetNotFound:
        dash = sh.add_worksheet(title="Dashboard", rows="300", cols="9")

    dash.clear()

    # ============ KOLOM A-D ============
    if include_utang:
        row10_left = ["🤝 BUKU UTANG & PIUTANG", "", "", ""]
        row11_left = ["Status", "Total (Awal)", "Telah Dibayar", "Sisa Belum Lunas"]
        row12_left = ["Utang Saya (Pinjam ke org)", '=SUMIF(\'Utang Piutang\'!C:C; "Utang"; \'Utang Piutang\'!D:D)', '=SUMIF(\'Utang Piutang\'!C:C; "Utang"; \'Utang Piutang\'!E:E)', "=B12-C12"]
        row13_left = ["Piutang Orang (Orang ngutang)", '=SUMIF(\'Utang Piutang\'!C:C; "Piutang"; \'Utang Piutang\'!D:D)', '=SUMIF(\'Utang Piutang\'!C:C; "Piutang"; \'Utang Piutang\'!E:E)', "=B13-C13"]
    else:
        row10_left = ["", "", "", ""]
        row11_left = ["", "", "", ""]
        row12_left = ["", "", "", ""]
        row13_left = ["", "", "", ""]

    blok_a = [
        ["📊 DASHBOARD KEUANGAN UTAMA", "", "", ""],                                  # 1
        ["Keterangan", "Total Pemasukan", "Total Pengeluaran", "Sisa Uang"],          # 2
        ["Semua Waktu", '=SUMIFS(Data!D:D; Data!C:C; "<>Kas Masuk")', '=SUMIFS(Data!E:E; Data!C:C; "<>Kas Keluar")', "=B3-C3"],  # 3
        ["", "", "", ""],                                                              # 4
        ["", "", "", ""],                                                              # 5
        ["💡 Analisis Keuangan", "", "", ""],                                          # 6
        ["Persentase Pengeluaran:", "=IFERROR(C3/B3; 0)", "", ""],                     # 7
        ["", "", "", ""],                                                              # 8
        ["", "", "", ""],                                                              # 9
        row10_left,                                                                    # 10
        row11_left,                                                                    # 11
        row12_left,                                                                    # 12
        row13_left,                                                                    # 13
        ["", "", "", ""],                                                              # 14
        ["", "", "", ""],                                                              # 15
        ["📅 RINGKASAN PER BULAN", "", "", ""],                                        # 16
        ["Bulan", "Pemasukan", "Pengeluaran", "Sisa Uang"],                            # 17
    ]
    dash.update(values=blok_a, range_name='A1:D17', value_input_option='USER_ENTERED')

    formula_per_bulan = [[
        '=IFERROR(SORT(UNIQUE(FILTER(TEXT(Data!A2:A; "yyyy-mm"); Data!A2:A<>""))); "")',
        '=ARRAYFORMULA(IF(A18:A300=""; ""; SUMIFS(Data!D:D; Data!A:A; ">="&DATEVALUE(A18:A300&"-01"); Data!A:A; "<"&EDATE(DATEVALUE(A18:A300&"-01");1); Data!C:C; "<>Kas Masuk"; Data!C:C; "<>Kas Keluar")))',
        '=ARRAYFORMULA(IF(A18:A300=""; ""; SUMIFS(Data!E:E; Data!A:A; ">="&DATEVALUE(A18:A300&"-01"); Data!A:A; "<"&EDATE(DATEVALUE(A18:A300&"-01");1); Data!C:C; "<>Kas Masuk"; Data!C:C; "<>Kas Keluar")))',
        '=ARRAYFORMULA(IF(A18:A300=""; ""; B18:B300-C18:C300))'
    ]]
    dash.update(values=formula_per_bulan, range_name='A18:D18', value_input_option='USER_ENTERED')

    # ============ KOLOM F-I ============
    if include_kas:
        row10_right = ["💵 RINGKASAN KAS", "", "", ""]
        row11_right = ["Keterangan", "Kas Masuk", "Kas Keluar", "Saldo Kas"]
        row12_right = ["Semua Waktu", '=SUMIF(Kas!C:C; "Masuk"; Kas!D:D)', '=SUMIF(Kas!C:C; "Keluar"; Kas!D:D)', "=G12-H12"]
    else:
        row10_right = ["", "", "", ""]
        row11_right = ["", "", "", ""]
        row12_right = ["", "", "", ""]

    blok_f = [
        ["📈 RINGKASAN KATEGORI", "", "", ""],                                         # 1
        ["Kategori", "Total Pengeluaran", "", ""],                                     # 2
        ["Makanan / Kuliner", '=SUMIF(Data!C:C; F3; Data!E:E)', "", ""],               # 3
        ["Transportasi", '=SUMIF(Data!C:C; F4; Data!E:E)', "", ""],                    # 4
        ["Belanja / Toko", '=SUMIF(Data!C:C; F5; Data!E:E)', "", ""],                  # 5
        ["Tagihan / Utilitas", '=SUMIF(Data!C:C; F6; Data!E:E)', "", ""],              # 6
        ["Umum / Lainnya", '=SUMIF(Data!C:C; F7; Data!E:E)', "", ""],                  # 7
        ["", "", "", ""],                                                              # 8
        ["", "", "", ""],                                                              # 9
        row10_right,                                                                   # 10
        row11_right,                                                                   # 11
        row12_right,                                                                   # 12
        ["", "", "", ""],                                                              # 13
        ["", "", "", ""],                                                              # 14
        ["", "", "", ""],                                                              # 15
        ["📅 RINGKASAN KAS PER BULAN", "", "", ""],                                    # 16
        ["Bulan", "Kas Masuk", "Kas Keluar", "Saldo Kas"],                             # 17
    ]
    dash.update(values=blok_f, range_name='F1:I17', value_input_option='USER_ENTERED')

    if include_kas:
        formula_kas_bulan = [[
            '=IFERROR(SORT(UNIQUE(FILTER(LEFT(Kas!A2:A; 7); Kas!A2:A<>""))); "")',
            '=ARRAYFORMULA(IF(F18:F300=""; ""; SUMIFS(Kas!D:D; Kas!A:A; F18:F300&"*"; Kas!C:C; "Masuk")))',
            '=ARRAYFORMULA(IF(F18:F300=""; ""; SUMIFS(Kas!D:D; Kas!A:A; F18:F300&"*"; Kas!C:C; "Keluar")))',
            '=ARRAYFORMULA(IF(F18:F300=""; ""; G18:G300-H18:H300))'
        ]]
        dash.update(values=formula_kas_bulan, range_name='F18:I18', value_input_option='USER_ENTERED')

    # ============ MERGE & FORMAT ============
    dash.merge_cells('A1:D1')
    dash.merge_cells('F1:I1')
    if include_utang:
        dash.merge_cells('A10:D10')
    if include_kas:
        dash.merge_cells('F10:I10')
    dash.merge_cells('A16:D16')
    dash.merge_cells('F16:I16')

    dash.columns_auto_resize(0, 8)

    idx = 0
    worksheet.update_index(idx); idx += 1
    if include_utang:
        sh.worksheet("Utang Piutang").update_index(idx); idx += 1
    if include_kas:
        sh.worksheet("Kas").update_index(idx); idx += 1
    dash.update_index(idx)

    dash.format("A1:D1", {"backgroundColor": {"red": 0.2, "green": 0.6, "blue": 0.85}, "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}, "horizontalAlignment": "CENTER"})
    dash.format("F1:I1", {"backgroundColor": {"red": 0.2, "green": 0.6, "blue": 0.85}, "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}, "horizontalAlignment": "CENTER"})
    dash.format("A2:D2", {"textFormat": {"bold": True}, "backgroundColor": {"red": 0.92, "green": 0.92, "blue": 0.92}, "horizontalAlignment": "CENTER"})
    dash.format("F2:G2", {"textFormat": {"bold": True}, "backgroundColor": {"red": 0.92, "green": 0.92, "blue": 0.92}, "horizontalAlignment": "CENTER"})

    if include_utang:
        dash.format("A10:D10", {"backgroundColor": {"red": 0.9, "green": 0.6, "blue": 0.1}, "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}, "horizontalAlignment": "CENTER"})
        dash.format("A11:D11", {"textFormat": {"bold": True}, "backgroundColor": {"red": 0.92, "green": 0.92, "blue": 0.92}, "horizontalAlignment": "CENTER"})
    if include_kas:
        dash.format("F10:I10", {"backgroundColor": {"red": 0.2, "green": 0.55, "blue": 0.3}, "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}, "horizontalAlignment": "CENTER"})
        dash.format("F11:I11", {"textFormat": {"bold": True}, "backgroundColor": {"red": 0.92, "green": 0.92, "blue": 0.92}, "horizontalAlignment": "CENTER"})

    dash.format("A16:D16", {"backgroundColor": {"red": 0.2, "green": 0.6, "blue": 0.85}, "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}, "horizontalAlignment": "CENTER"})
    dash.format("F16:I16", {"backgroundColor": {"red": 0.2, "green": 0.6, "blue": 0.85}, "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}, "horizontalAlignment": "CENTER"})
    dash.format("A17:D17", {"textFormat": {"bold": True}, "backgroundColor": {"red": 0.92, "green": 0.92, "blue": 0.92}, "horizontalAlignment": "CENTER"})
    dash.format("F17:I17", {"textFormat": {"bold": True}, "backgroundColor": {"red": 0.92, "green": 0.92, "blue": 0.92}, "horizontalAlignment": "CENTER"})

    return True

def cari_semua_baris_by_nama(sheet, nama):
    """Cari SEMUA baris (apapun status/jenis) yang namanya cocok persis (case-insensitive).
    Dipakai khusus untuk /edithutang & /editbayarhutang - beda dari cari_semua_baris_utang_piutang
    yang cuma ambil yang belum lunas, di sini sengaja termasuk yang sudah lunas juga
    karena tujuannya KOREKSI data (bisa saja typo baru ketahuan setelah lunas)."""
    all_values = sheet.get_all_values()
    nama_cari = nama.strip().lower()
    hasil = []
    for idx, row in enumerate(all_values[1:], start=2):
        if len(row) < 6:
            continue
        if row[1].strip().lower() == nama_cari:
            hasil.append(idx)
    return hasil

def edit_nilai_utang_piutang(spreadsheet_id, row_idx, field, nilai_baru):
    """Koreksi LANGSUNG (overwrite, bukan tambah) nilai 'jumlah_awal' (kolom D) atau
    'telah_dibayar' (kolom E) pada baris tertentu di tab Utang Piutang, lalu update status.
    Return (sukses, jumlah_awal_final, telah_dibayar_final, status_final)."""
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sheet = sh.worksheet("Utang Piutang")
        row = sheet.row_values(row_idx)
        jumlah_awal = parse_angka_sheet(row[3] if len(row) > 3 else 0)
        telah_dibayar = parse_angka_sheet(row[4] if len(row) > 4 else 0)
        nilai_baru_int = int(round(nilai_baru))

        if field == 'jumlah_awal':
            jumlah_awal = nilai_baru_int
            sheet.update(f"D{row_idx}", [[jumlah_awal]], value_input_option='USER_ENTERED')
        else:  # 'telah_dibayar'
            telah_dibayar = nilai_baru_int
            sheet.update(f"E{row_idx}", [[telah_dibayar]], value_input_option='USER_ENTERED')

        status_baru = "Lunas" if telah_dibayar >= jumlah_awal else "Belum Lunas"
        sheet.update(f"F{row_idx}", [[status_baru]], value_input_option='USER_ENTERED')
        return True, jumlah_awal, telah_dibayar, status_baru
    except Exception as e:
        print(f"Gagal edit nilai utang/piutang: {e}")
        return False, 0, 0, ""

def proses_utang_baru(bot, message, user_id, spreadsheet_id, nama, jenis, nominal, tipe_dompet, tanggal_custom=None):
    """Alur /utang atau /piutang BARU. Kalau nama+jenis yang sama masih ada yang
    belum lunas, tanya dulu ke user: baris baru (terpisah) atau tambahan ke yang lama."""
    keterangan_ledger = f"{'Utang' if jenis == 'Utang' else 'Ngutangin'}: {nama}"
    kategori = "Berhutang (Utang Masuk)" if jenis == "Utang" else "Ngutangin (Piutang Keluar)"
    is_pemasukan = (jenis == "Utang")  # Utang = kita terima uang; Piutang = kita kasih uang keluar

    row_idx = None
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sheet = sh.worksheet("Utang Piutang")
        row_idx = cari_baris_utang_piutang(sheet, nama, jenis)
    except Exception as e:
        print(f"Tab Utang Piutang tidak ditemukan saat cek duplikat: {e}")

    if row_idx is not None:
        if user_id not in temp_data: temp_data[user_id] = {}
        temp_data[user_id]['pending_utang'] = {
            'nama': nama, 'jenis': jenis, 'nominal': nominal, 'tipe_dompet': tipe_dompet,
            'keterangan_ledger': keterangan_ledger, 'kategori': kategori, 'is_pemasukan': is_pemasukan,
            'spreadsheet_id': spreadsheet_id, 'row_idx': row_idx, 'tanggal_custom': tanggal_custom
        }
        user_states[user_id] = 'WAITING_UTANG_DUPLICATE_CHOICE'
        markup = InlineKeyboardMarkup()
        markup.row(
            InlineKeyboardButton("🆕 Baru (baris terpisah)", callback_data="utangdup_baru"),
            InlineKeyboardButton("➕ Tambahan ke yang lama", callback_data="utangdup_tambah")
        )
        bot.reply_to(message, f"⚠️ '{nama}' sudah punya catatan {jenis.lower()} yang belum lunas.\nIni {jenis.lower()} baru (baris terpisah) atau tambahan ke yang lama?", reply_markup=markup)
        return

    _selesaikan_utang_baru(bot, message, user_id, spreadsheet_id, nama, jenis, nominal, tipe_dompet,
                            keterangan_ledger, kategori, is_pemasukan, mode='baru', tanggal_custom=tanggal_custom)

def _selesaikan_utang_baru(bot, message, user_id, spreadsheet_id, nama, jenis, nominal, tipe_dompet,
                            keterangan_ledger, kategori, is_pemasukan, mode, row_idx=None, tanggal_custom=None):
    icon = "🟢" if is_pemasukan else "🔴"
    if catat_ke_sheets(spreadsheet_id, keterangan_ledger, nominal, is_pemasukan, tipe_dompet, kategori, tanggal_custom=tanggal_custom):
        if mode == 'baru':
            ok = catat_utang_piutang_baru(spreadsheet_id, nama, jenis, nominal, tanggal_custom=tanggal_custom)
            info = f"\n📒 Dicatat sbg {jenis} baru: {nama}" if ok else "\n⚠️ Gagal mencatat ke Buku Utang & Piutang."
        else:  # mode == 'tambah'
            ok = tambah_jumlah_utang_piutang(spreadsheet_id, row_idx, nominal)
            info = f"\n📒 Ditambahkan ke catatan {jenis} lama: {nama}" if ok else "\n⚠️ Gagal menambahkan ke catatan lama."
        bot.reply_to(message, f"✅ Berhasil dicatat!\n📌 {keterangan_ledger}\n💼 Dompet: `{tipe_dompet}`\n💰 Rp {nominal:,.0f} ({icon}){info}", parse_mode="Markdown")
    else:
        bot.reply_to(message, "❌ Gagal mencatat ke Google Sheets.")
    user_states[user_id] = 'IDLE'

def proses_pembayaran_utang(bot, message, user_id, spreadsheet_id, nama, jenis, nominal, tipe_dompet, tanggal_custom=None):
    """Alur /bayarutang (jenis='Utang') atau /terimapiutang (jenis='Piutang').
    Kalau nama+jenis yang sama punya lebih dari satu baris belum lunas, tanya user
    mau bayar yang mana."""
    keterangan_ledger = f"{'Bayar Utang' if jenis == 'Utang' else 'Terima Piutang'}: {nama}"
    kategori = "Bayar Utang" if jenis == "Utang" else "Terima Piutang"
    is_pemasukan = (jenis == "Piutang")  # bayar utang = uang keluar; terima piutang = uang masuk

    kandidat = []
    sheet = None
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sheet = sh.worksheet("Utang Piutang")
        kandidat = cari_semua_baris_utang_piutang(sheet, nama, jenis)
    except Exception as e:
        print(f"Tab Utang Piutang tidak ditemukan saat cari pembayaran: {e}")

    if len(kandidat) > 1:
        if user_id not in temp_data: temp_data[user_id] = {}
        temp_data[user_id]['pending_bayar'] = {
            'nama': nama, 'jenis': jenis, 'nominal': nominal, 'tipe_dompet': tipe_dompet,
            'keterangan_ledger': keterangan_ledger, 'kategori': kategori, 'is_pemasukan': is_pemasukan,
            'spreadsheet_id': spreadsheet_id, 'kandidat_rows': kandidat, 'tanggal_custom': tanggal_custom
        }
        user_states[user_id] = 'WAITING_BAYAR_PILIH_BARIS'
        markup = InlineKeyboardMarkup()
        for idx in kandidat[:5]:  # batasi 5 tombol biar tidak kepanjangan
            row = sheet.row_values(idx)
            jumlah_awal = parse_angka_sheet(row[3])
            telah_dibayar = parse_angka_sheet(row[4])
            sisa = jumlah_awal - telah_dibayar
            tanggal = row[0][:10] if row[0] else f"Baris {idx}"
            markup.row(InlineKeyboardButton(f"{tanggal} - Sisa Rp{sisa:,.0f}", callback_data=f"bayarpilih_{idx}"))
        bot.reply_to(message, f"⚠️ '{nama}' punya {len(kandidat)} catatan {jenis.lower()} yang belum lunas. Pilih yang mana yang mau dibayar:", reply_markup=markup)
        return

    row_idx = kandidat[0] if kandidat else None
    _selesaikan_pembayaran(bot, message, user_id, spreadsheet_id, nama, jenis, nominal, tipe_dompet,
                            keterangan_ledger, kategori, is_pemasukan, row_idx, tanggal_custom=tanggal_custom)

def _selesaikan_pembayaran(bot, message, user_id, spreadsheet_id, nama, jenis, nominal, tipe_dompet,
                            keterangan_ledger, kategori, is_pemasukan, row_idx, tanggal_custom=None):
    icon = "🟢" if is_pemasukan else "🔴"
    if catat_ke_sheets(spreadsheet_id, keterangan_ledger, nominal, is_pemasukan, tipe_dompet, kategori, tanggal_custom=tanggal_custom):
        if row_idx is not None:
            ok = bayar_utang_piutang_by_row(spreadsheet_id, row_idx, nominal)
            info = f"\n📒 Buku {jenis} untuk {nama} diperbarui." if ok else "\n⚠️ Gagal update Buku Utang & Piutang."
        else:
            info = f"\n⚠️ Tidak ditemukan catatan {jenis.lower()} atas nama '{nama}' yang belum lunas. Transaksi tetap tercatat di ledger, tapi buku utang tidak berubah."
        bot.reply_to(message, f"✅ Berhasil dicatat!\n📌 {keterangan_ledger}\n💼 Dompet: `{tipe_dompet}`\n💰 Rp {nominal:,.0f} ({icon}){info}", parse_mode="Markdown")
    else:
        bot.reply_to(message, "❌ Gagal mencatat ke Google Sheets.")
    user_states[user_id] = 'IDLE'

def cek_aktif(message):
    return user_states.get(message.from_user.id) != 'STOPPED'

# --- COMMAND HANDLERS ---
@bot.message_handler(commands=['start'])
def cmd_start(message):
    user_states[message.from_user.id] = 'IDLE'
    bot.reply_to(message, "🤖 **Bot Pencatat Keuangan Terpisah (Cash & Cashless) Aktif!**\nGunakan menu perintah (/) di kiri bawah untuk mulai mencatat.", parse_mode="Markdown")

@bot.message_handler(commands=['stop'])
def cmd_stop(message):
    user_states[message.from_user.id] = 'STOPPED'
    bot.reply_to(message, "🛑 Bot dihentikan sementara.")

@bot.message_handler(commands=['setlink'])
def cmd_link(message):
    if not cek_aktif(message): return
    user_states[message.from_user.id] = 'WAITING_LINK'
    bot.reply_to(message, "🔗 Silakan kirim URL / Link Google Sheets Anda (pastikan akses 'Anyone with the link can Edit'):")

@bot.message_handler(commands=['setutangpiutang'])
def cmd_setutangpiutang(message):
    if not cek_aktif(message): return
    user_id = message.from_user.id
    spreadsheet_id = ambil_link_user(user_id)
    if not spreadsheet_id:
        bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
        return
    pesan_loading = bot.reply_to(message, "⚙️ Menyiapkan tab Utang Piutang...")
    try:
        sh = gc.open_by_key(spreadsheet_id)
        try:
            sh.worksheet("Utang Piutang")
            sudah_ada = True
        except gspread.exceptions.WorksheetNotFound:
            sudah_ada = False
        pastikan_sheet_utang_piutang(sh)
        bangun_dashboard(spreadsheet_id)
        if sudah_ada:
            teks_hasil = "✅ Tab Utang Piutang sudah aktif sebelumnya. Dashboard disegarkan."
        else:
            teks_hasil = "✅ Tab Utang Piutang berhasil dibuat!\nSekarang bisa pakai /utang, /piutang, /bayarutang, /terimapiutang, /edithutang, /editbayarhutang, dan /cekutangpiutang."
        bot.edit_message_text(teks_hasil, chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
    except Exception as e:
        bot.edit_message_text(f"❌ Gagal setup tab Utang Piutang: {e}", chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)

@bot.message_handler(commands=['setkas'])
def cmd_setkas(message):
    if not cek_aktif(message): return
    user_id = message.from_user.id
    spreadsheet_id = ambil_link_user(user_id)
    if not spreadsheet_id:
        bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
        return
    pesan_loading = bot.reply_to(message, "⚙️ Menyiapkan tab Kas...")
    try:
        sh = gc.open_by_key(spreadsheet_id)
        try:
            sh.worksheet("Kas")
            sudah_ada = True
        except gspread.exceptions.WorksheetNotFound:
            sudah_ada = False
        pastikan_sheet_kas(sh)
        bangun_dashboard(spreadsheet_id)
        if sudah_ada:
            teks_hasil = "✅ Tab Kas sudah aktif sebelumnya. Dashboard disegarkan."
        else:
            teks_hasil = "✅ Tab Kas berhasil dibuat!\nUang kas dicatat terpisah total dari saldo pribadi Anda.\nPakai /bayaruangkas untuk catat kas masuk, /ceksaldokas untuk lihat ringkasannya. Untuk kas keluar, /pengeluaran sekarang akan menanyakan sumber dananya (Kas atau Pribadi)."
        bot.edit_message_text(teks_hasil, chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
    except Exception as e:
        bot.edit_message_text(f"❌ Gagal setup tab Kas: {e}", chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)

@bot.message_handler(commands=['bayaruangkas'])
def cmd_bayaruangkas(message):
    if not cek_aktif(message): return
    user_id = message.from_user.id
    spreadsheet_id = ambil_link_user(user_id)
    if not spreadsheet_id:
        bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
        return
    if not cek_sheet_ada(spreadsheet_id, "Kas"):
        bot.reply_to(message, "⚠️ Tab Kas belum diaktifkan. Jalankan /setkas dulu.")
        return
    user_states[user_id] = 'WAITING_KAS_MASUK'
    bot.reply_to(message, "💵 **Mode Bayar Kas**\nKetik nama & nominal, misal: `Budi 20000`\n\nBisa juga banyak orang sekaligus, satu per baris:\n`Budi 20000`\n`Ani 20000`\n`Citra 20000`")

@bot.message_handler(commands=['ceksaldokas'])
def cmd_ceksaldokas(message):
    if not cek_aktif(message): return
    user_id = message.from_user.id
    spreadsheet_id = ambil_link_user(user_id)
    if not spreadsheet_id:
        bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
        return
    if not cek_sheet_ada(spreadsheet_id, "Kas"):
        bot.reply_to(message, "⚠️ Tab Kas belum diaktifkan. Jalankan /setkas dulu.")
        return

    pesan_loading = bot.reply_to(message, "🔍 Mengambil ringkasan kas...")
    ringkasan = ambil_ringkasan_kas(spreadsheet_id)
    saldo = ringkasan['total_masuk'] - ringkasan['total_keluar']

    pesan = "💵 *RINGKASAN KAS*\n"
    pesan += f"📥 Total Masuk: Rp {ringkasan['total_masuk']:,.0f}\n"
    pesan += f"📤 Total Keluar: Rp {ringkasan['total_keluar']:,.0f}\n"
    pesan += f"💰 Saldo Kas: Rp {saldo:,.0f}\n\n"

    nama_bulan = datetime.now().strftime("%B %Y")
    pesan += f"📅 *Bulan Ini ({nama_bulan})*\n"
    pesan += f"Masuk: Rp {ringkasan['bulan_masuk']:,.0f} | Keluar: Rp {ringkasan['bulan_keluar']:,.0f}\n"
    if ringkasan['detail_bulan_ini']:
        for nama, jumlah in sorted(ringkasan['detail_bulan_ini'].items(), key=lambda x: -x[1]):
            pesan += f"  • {nama}: Rp {jumlah:,.0f}\n"
    else:
        pesan += "  Belum ada yang bayar bulan ini\n"

    bot.edit_message_text(pesan, chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id, parse_mode="Markdown")

@bot.message_handler(commands=['pengeluaran'])
def cmd_pengeluaran(message):
    if not cek_aktif(message): return
    user_states[message.from_user.id] = 'WAITING_PENGELUARAN'
    bot.reply_to(message, "🔴 **Mode Pengeluaran**\nKirim nominal pengeluaran beserta jenisnya (Contoh: `Makan 25000 cash` atau `Bensin 20000 cashless`).")

@bot.message_handler(commands=['pemasukan'])
def cmd_pemasukan(message):
    if not cek_aktif(message): return
    user_states[message.from_user.id] = 'WAITING_PEMASUKAN'
    bot.reply_to(message, "🟢 **Mode Pemasukan**\nKirim nominal pemasukan (Contoh: `Gaji 5000000 cashless` atau `Jual barang 100000 cash`).")

@bot.message_handler(commands=['utang'])
def cmd_utang(message):
    if not cek_aktif(message): return
    user_states[message.from_user.id] = 'WAITING_UTANG'
    bot.reply_to(message, "📥 **Mode Utang Baru**\nContoh: `Utang ke Budi 500000 cash`")

@bot.message_handler(commands=['piutang'])
def cmd_piutang(message):
    if not cek_aktif(message): return
    user_states[message.from_user.id] = 'WAITING_PIUTANG'
    bot.reply_to(message, "📤 **Mode Ngutangin (Piutang)**\nContoh: `Ngutangin Ani 100000 cashless`")

@bot.message_handler(commands=['bayarutang'])
def cmd_bayarutang(message):
    if not cek_aktif(message): return
    user_states[message.from_user.id] = 'WAITING_BAYAR_UTANG'
    bot.reply_to(message, "💳 **Mode Bayar Utang**\nContoh: `Bayar utang Budi 200000 cashless`")

@bot.message_handler(commands=['terimapiutang'])
def cmd_terimapiutang(message):
    if not cek_aktif(message): return
    user_states[message.from_user.id] = 'WAITING_TERIMA_PIUTANG'
    bot.reply_to(message, "💰 **Mode Terima Piutang**\nContoh: `Ani bayar utang 50000 cash`")

@bot.message_handler(commands=['saldoawal'])
def cmd_saldoawal(message):
    if not cek_aktif(message): return
    user_states[message.from_user.id] = 'WAITING_SALDO_AWAL'
    bot.reply_to(message, "🏦 **Mode Saldo Awal**\nContoh: `Saldo dompet 500000 cash` atau `M-Banking 2000000 cashless`")

@bot.message_handler(commands=['adjustsaldo', 'editsaldo'])
def cmd_editsaldo(message):
    if not cek_aktif(message): return
    user_states[message.from_user.id] = 'WAITING_ADJUST'
    bot.reply_to(message, "⚖️ **Mode Penyesuaian Saldo**\nKirim saldo riil Anda sekarang beserta jenisnya (Contoh: `1500000 cashless` atau `50000 cash`).")

@bot.message_handler(commands=['splitbill'])
def cmd_splitbill(message):
    if not cek_aktif(message): return
    user_states[message.from_user.id] = 'WAITING_SPLIT_BILL_FOTO'
    if message.from_user.id not in temp_data:
        temp_data[message.from_user.id] = {}
    temp_data[message.from_user.id]['raw_struk'] = ''
    bot.reply_to(message, "🍕 **Mode Split Bill Pintar**\nSilakan **kirim foto struk belanja / restoran** terlebih dahulu.")

@bot.message_handler(commands=['edithutang'])
def cmd_edithutang(message):
    if not cek_aktif(message): return
    user_id = message.from_user.id
    spreadsheet_id = ambil_link_user(user_id)
    if not spreadsheet_id:
        bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
        return
    if user_id not in temp_data: temp_data[user_id] = {}
    temp_data[user_id]['edit_field'] = 'jumlah_awal'
    temp_data[user_id]['edit_spreadsheet_id'] = spreadsheet_id
    user_states[user_id] = 'WAITING_EDIT_UTANG_NAMA'
    bot.reply_to(message, "✏️ *Koreksi Jumlah Awal Utang/Piutang*\n(ini untuk perbaiki salah ketik, bukan mencatat pembayaran baru - pakai /bayarutang atau /terimapiutang untuk itu)\n\nKetik nama orang/layanan yang datanya mau dikoreksi:", parse_mode="Markdown")

@bot.message_handler(commands=['editbayarhutang'])
def cmd_editbayarhutang(message):
    if not cek_aktif(message): return
    user_id = message.from_user.id
    spreadsheet_id = ambil_link_user(user_id)
    if not spreadsheet_id:
        bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
        return
    if user_id not in temp_data: temp_data[user_id] = {}
    temp_data[user_id]['edit_field'] = 'telah_dibayar'
    temp_data[user_id]['edit_spreadsheet_id'] = spreadsheet_id
    user_states[user_id] = 'WAITING_EDIT_UTANG_NAMA'
    bot.reply_to(message, "✏️ *Koreksi Telah Dibayar Utang/Piutang*\n(ini untuk perbaiki salah catat jumlah yang sudah dibayar, bukan mencatat pembayaran baru)\n\nKetik nama orang/layanan yang datanya mau dikoreksi:", parse_mode="Markdown")

@bot.message_handler(commands=['ceksaldo'])
def cmd_ceksaldo(message):
    if not cek_aktif(message): return
    user_id = message.from_user.id
    spreadsheet_id = ambil_link_user(user_id)
    if not spreadsheet_id:
        bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
        return

    pesan_loading = bot.reply_to(message, "🔍 Mengambil saldo...")

    saldo_cash = ambil_saldo_terakhir(spreadsheet_id, "Cash")
    saldo_cashless = ambil_saldo_terakhir(spreadsheet_id, "Cashless")
    saldo_total = saldo_cash + saldo_cashless

    pesan = "💰 *RINGKASAN SALDO*\n"
    pesan += f"💵 Cash: Rp {saldo_cash:,.0f}\n"
    pesan += f"💳 Cashless: Rp {saldo_cashless:,.0f}\n"
    pesan += f"📊 Total: Rp {saldo_total:,.0f}"

    bot.edit_message_text(pesan, chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id, parse_mode="Markdown")

@bot.message_handler(commands=['cekutangpiutang'])
def cmd_cekutangpiutang(message):
    if not cek_aktif(message): return
    user_id = message.from_user.id
    spreadsheet_id = ambil_link_user(user_id)
    if not spreadsheet_id:
        bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
        return

    pesan_loading = bot.reply_to(message, "🔍 Mengambil data utang & piutang...")

    ringkasan = ambil_ringkasan_utang_piutang(spreadsheet_id)

    pesan = "🔴 *UTANG SAYA* (belum lunas)\n"
    if ringkasan['detail_utang']:
        for nama, sisa in sorted(ringkasan['detail_utang'].items(), key=lambda x: -x[1]):
            pesan += f"  • {nama}: Rp {sisa:,.0f}\n"
        pesan += f"  Total: *Rp {ringkasan['total_utang']:,.0f}*\n\n"
    else:
        pesan += "  Tidak ada utang aktif ✅\n\n"

    pesan += "🟢 *PIUTANG SAYA* (belum ditagih/dibayar)\n"
    if ringkasan['detail_piutang']:
        for nama, sisa in sorted(ringkasan['detail_piutang'].items(), key=lambda x: -x[1]):
            pesan += f"  • {nama}: Rp {sisa:,.0f}\n"
        pesan += f"  Total: *Rp {ringkasan['total_piutang']:,.0f}*\n"
    else:
        pesan += "  Tidak ada piutang aktif ✅\n"

    bot.edit_message_text(pesan, chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id, parse_mode="Markdown")


# --- CALLBACK HANDLER: KONFIRMASI UTANG/PIUTANG BARU VS DUPLIKAT NAMA ---
@bot.callback_query_handler(func=lambda call: call.data in ['utangdup_baru', 'utangdup_tambah'])
def handle_utang_duplicate_choice(call):
    user_id = call.from_user.id
    if user_states.get(user_id) != 'WAITING_UTANG_DUPLICATE_CHOICE':
        bot.answer_callback_query(call.id, "Sesi sudah kedaluwarsa.")
        return

    pending = temp_data.get(user_id, {}).get('pending_utang')
    if not pending:
        bot.answer_callback_query(call.id, "Data tidak ditemukan, silakan ulangi command-nya.")
        user_states[user_id] = 'IDLE'
        return

    bot.answer_callback_query(call.id)
    mode = 'baru' if call.data == 'utangdup_baru' else 'tambah'
    bot.edit_message_text("⚙️ Menyimpan...", chat_id=call.message.chat.id, message_id=call.message.message_id)

    icon = "🟢" if pending['is_pemasukan'] else "🔴"
    if catat_ke_sheets(pending['spreadsheet_id'], pending['keterangan_ledger'], pending['nominal'],
                        pending['is_pemasukan'], pending['tipe_dompet'], pending['kategori'],
                        tanggal_custom=pending.get('tanggal_custom')):
        if mode == 'baru':
            ok = catat_utang_piutang_baru(pending['spreadsheet_id'], pending['nama'], pending['jenis'], pending['nominal'], tanggal_custom=pending.get('tanggal_custom'))
            info = f"\n📒 Dicatat sbg {pending['jenis']} baru: {pending['nama']}" if ok else "\n⚠️ Gagal mencatat ke Buku Utang & Piutang."
        else:
            ok = tambah_jumlah_utang_piutang(pending['spreadsheet_id'], pending['row_idx'], pending['nominal'])
            info = f"\n📒 Ditambahkan ke catatan {pending['jenis']} lama: {pending['nama']}" if ok else "\n⚠️ Gagal menambahkan ke catatan lama."
        bot.edit_message_text(
            f"✅ Berhasil dicatat!\n📌 {pending['keterangan_ledger']}\n💼 Dompet: {pending['tipe_dompet']}\n💰 Rp {pending['nominal']:,.0f} ({icon}){info}",
            chat_id=call.message.chat.id, message_id=call.message.message_id
        )
    else:
        bot.edit_message_text("❌ Gagal mencatat ke Google Sheets.", chat_id=call.message.chat.id, message_id=call.message.message_id)

    user_states[user_id] = 'IDLE'
    temp_data[user_id].pop('pending_utang', None)

# --- CALLBACK HANDLER: PILIH BARIS MANA YANG DIBAYAR (kalau nama+jenis punya >1 catatan belum lunas) ---
@bot.callback_query_handler(func=lambda call: call.data.startswith('bayarpilih_'))
def handle_bayar_pilih_baris(call):
    user_id = call.from_user.id
    if user_states.get(user_id) != 'WAITING_BAYAR_PILIH_BARIS':
        bot.answer_callback_query(call.id, "Sesi sudah kedaluwarsa.")
        return

    pending = temp_data.get(user_id, {}).get('pending_bayar')
    if not pending:
        bot.answer_callback_query(call.id, "Data tidak ditemukan, silakan ulangi command-nya.")
        user_states[user_id] = 'IDLE'
        return

    try:
        row_idx = int(call.data.split('_', 1)[1])
    except ValueError:
        bot.answer_callback_query(call.id, "Pilihan tidak valid.")
        return
    if row_idx not in pending['kandidat_rows']:
        bot.answer_callback_query(call.id, "Pilihan tidak valid.")
        return

    bot.answer_callback_query(call.id)
    bot.edit_message_text("⚙️ Menyimpan...", chat_id=call.message.chat.id, message_id=call.message.message_id)

    icon = "🟢" if pending['is_pemasukan'] else "🔴"
    if catat_ke_sheets(pending['spreadsheet_id'], pending['keterangan_ledger'], pending['nominal'],
                        pending['is_pemasukan'], pending['tipe_dompet'], pending['kategori'],
                        tanggal_custom=pending.get('tanggal_custom')):
        ok = bayar_utang_piutang_by_row(pending['spreadsheet_id'], row_idx, pending['nominal'])
        info = f"\n📒 Buku {pending['jenis']} untuk {pending['nama']} diperbarui." if ok else "\n⚠️ Gagal update Buku Utang & Piutang."
        bot.edit_message_text(
            f"✅ Berhasil dicatat!\n📌 {pending['keterangan_ledger']}\n💼 Dompet: {pending['tipe_dompet']}\n💰 Rp {pending['nominal']:,.0f} ({icon}){info}",
            chat_id=call.message.chat.id, message_id=call.message.message_id
        )
    else:
        bot.edit_message_text("❌ Gagal mencatat ke Google Sheets.", chat_id=call.message.chat.id, message_id=call.message.message_id)

    user_states[user_id] = 'IDLE'
    temp_data[user_id].pop('pending_bayar', None)

# --- CALLBACK HANDLER: PILIH BARIS UNTUK /edithutang & /editbayarhutang ---
@bot.callback_query_handler(func=lambda call: call.data.startswith('editrow_'))
def handle_edit_pilih_baris(call):
    user_id = call.from_user.id
    if user_states.get(user_id) != 'WAITING_EDIT_UTANG_PILIH_BARIS':
        bot.answer_callback_query(call.id, "Sesi sudah kedaluwarsa.")
        return

    pending_kandidat = temp_data.get(user_id, {}).get('edit_kandidat', [])
    try:
        row_idx = int(call.data.split('_', 1)[1])
    except ValueError:
        bot.answer_callback_query(call.id, "Pilihan tidak valid.")
        return
    if row_idx not in pending_kandidat:
        bot.answer_callback_query(call.id, "Pilihan tidak valid.")
        return

    spreadsheet_id = temp_data.get(user_id, {}).get('edit_spreadsheet_id')
    field = temp_data.get(user_id, {}).get('edit_field', 'jumlah_awal')
    label_field = "Jumlah Awal" if field == 'jumlah_awal' else "Telah Dibayar"

    bot.answer_callback_query(call.id)
    try:
        sh = gc.open_by_key(spreadsheet_id)
        sheet = sh.worksheet("Utang Piutang")
        row = sheet.row_values(row_idx)
        nilai_sekarang = parse_angka_sheet(row[3] if field == 'jumlah_awal' else row[4])
        info = f"{row[1]} ({row[2]})"
    except Exception:
        nilai_sekarang = 0
        info = "data terpilih"

    temp_data[user_id]['edit_row_idx'] = row_idx
    user_states[user_id] = 'WAITING_EDIT_UTANG_NILAI_BARU'
    bot.edit_message_text(
        f"📋 {info} - {label_field} saat ini: Rp {nilai_sekarang:,.0f}\nBalas pesan ini dengan nilai {label_field} yang benar:",
        chat_id=call.message.chat.id, message_id=call.message.message_id
    )

# --- CALLBACK HANDLER: PILIHAN SUMBER DANA (KAS ATAU PRIBADI) - HANYA MUNCUL KALAU TAB KAS AKTIF ---
@bot.callback_query_handler(func=lambda call: call.data in ['sumberdana_kas', 'sumberdana_pribadi'])
def handle_sumber_dana_choice(call):
    user_id = call.from_user.id
    if user_states.get(user_id) != 'WAITING_PENGELUARAN_SUMBER_CHOICE':
        bot.answer_callback_query(call.id, "Sesi sudah kedaluwarsa.")
        return
    pending = temp_data.get(user_id, {}).get('pending_pengeluaran')
    if not pending:
        bot.answer_callback_query(call.id, "Data tidak ditemukan, silakan ulangi command-nya.")
        user_states[user_id] = 'IDLE'
        return

    bot.answer_callback_query(call.id)
    pending['sumber_dana'] = 'kas' if call.data == 'sumberdana_kas' else 'pribadi'

    user_states[user_id] = 'WAITING_PENGELUARAN_ITEM_CHOICE'
    markup = InlineKeyboardMarkup()
    markup.row(InlineKeyboardButton("📝 Uraikan per item", callback_data="itemchoice_ya"),
               InlineKeyboardButton("📦 Satu baris saja", callback_data="itemchoice_tidak"))
    info_item = f" ({len(pending['items_ai'])} item terbaca)" if pending.get('items_ai') else ""
    sumber_label = "Kas" if pending['sumber_dana'] == 'kas' else "Pribadi"
    bot.edit_message_text(
        f"💰 Rp {pending['nominal']:,.0f} - {pending['keterangan']} (sumber: {sumber_label}){info_item}\nMau diuraikan per item atau dicatat satu baris saja?",
        chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=markup
    )

def tampilkan_pilihan_lanjutan_pengeluaran(bot, message, user_id, pending, pesan_untuk_diedit=None):
    """Simpan data pengeluaran yang masih pending, lalu tentukan langkah berikutnya: kalau
    tab Kas aktif, tanya dulu sumber dananya (Kas/Pribadi); kalau tidak ada tab Kas, langsung
    lanjut ke pertanyaan uraikan-per-item seperti biasa (sumber dana otomatis 'pribadi').
    pesan_untuk_diedit: kalau diisi (objek pesan loading sebelumnya), pesan itu DIEDIT jadi
    prompt ini alih-alih kirim pesan baru - biar chat tidak menumpuk."""
    if user_id not in temp_data: temp_data[user_id] = {}
    temp_data[user_id]['pending_pengeluaran'] = pending
    info_item = f" ({len(pending['items_ai'])} item terbaca)" if pending.get('items_ai') else ""

    def kirim(teks, markup):
        if pesan_untuk_diedit:
            bot.edit_message_text(teks, chat_id=pesan_untuk_diedit.chat.id, message_id=pesan_untuk_diedit.message_id, reply_markup=markup)
        else:
            bot.reply_to(message, teks, reply_markup=markup)

    if cek_sheet_ada(pending['spreadsheet_id'], "Kas"):
        user_states[user_id] = 'WAITING_PENGELUARAN_SUMBER_CHOICE'
        markup = InlineKeyboardMarkup()
        markup.row(InlineKeyboardButton("👛 Uang Pribadi", callback_data="sumberdana_pribadi"),
                   InlineKeyboardButton("💵 Uang Kas", callback_data="sumberdana_kas"))
        kirim(f"💰 Rp {pending['nominal']:,.0f} - {pending['keterangan']}{info_item}\nPakai uang Kas atau uang pribadi?", markup)
        return

    pending['sumber_dana'] = 'pribadi'
    user_states[user_id] = 'WAITING_PENGELUARAN_ITEM_CHOICE'
    markup = InlineKeyboardMarkup()
    markup.row(InlineKeyboardButton("📝 Uraikan per item", callback_data="itemchoice_ya"),
               InlineKeyboardButton("📦 Satu baris saja", callback_data="itemchoice_tidak"))
    kirim(f"💰 Rp {pending['nominal']:,.0f} - {pending['keterangan']}{info_item}\nMau diuraikan per item atau dicatat satu baris saja?", markup)

# --- CALLBACK HANDLER: PILIHAN URAIKAN PENGELUARAN PER ITEM ATAU TIDAK ---
def _teks_konfirmasi_item(items, pakai_kas):
    daftar = "\n".join(f"  • {n}: Rp {h:,.0f}" for n, h in items)
    total = sum(h for _, h in items)
    sumber_info = " (sumber: Kas)" if pakai_kas else ""
    return f"📋 *Konfirmasi {len(items)} item*{sumber_info}\n{daftar}\n💰 Total: Rp {total:,.0f}\n\nSudah benar?"

def _markup_konfirmasi_item():
    markup = InlineKeyboardMarkup()
    markup.row(InlineKeyboardButton("✅ Ya, catat", callback_data="itemkonfirmasi_ya"),
               InlineKeyboardButton("✏️ Ketik ulang", callback_data="itemkonfirmasi_ulang"))
    markup.row(InlineKeyboardButton("❌ Batal", callback_data="itemkonfirmasi_batal"))
    return markup

# --- CALLBACK HANDLER: KONFIRMASI DAFTAR ITEM SEBELUM DICATAT (baik dari AI foto maupun ketik manual) ---
@bot.callback_query_handler(func=lambda call: call.data in ['itemkonfirmasi_ya', 'itemkonfirmasi_ulang', 'itemkonfirmasi_batal'])
def handle_item_konfirmasi(call):
    user_id = call.from_user.id
    if user_states.get(user_id) != 'WAITING_ITEM_KONFIRMASI':
        bot.answer_callback_query(call.id, "Sesi sudah kedaluwarsa.")
        return
    pending = temp_data.get(user_id, {}).get('pending_pengeluaran')
    if not pending or 'items_final' not in pending:
        bot.answer_callback_query(call.id, "Data tidak ditemukan, silakan ulangi command-nya.")
        user_states[user_id] = 'IDLE'
        return

    bot.answer_callback_query(call.id)

    if call.data == 'itemkonfirmasi_batal':
        bot.edit_message_text("❌ Dibatalkan, tidak ada yang dicatat.", chat_id=call.message.chat.id, message_id=call.message.message_id)
        user_states[user_id] = 'IDLE'
        temp_data[user_id].pop('pending_pengeluaran', None)
        return

    if call.data == 'itemkonfirmasi_ulang':
        user_states[user_id] = 'WAITING_PENGELUARAN_ITEM_LIST'
        bot.edit_message_text(
            "📝 Ketik ulang daftar item, satu per baris, format:\nnama - harga\n\nContoh:\nNasi goreng - 25000\nEs teh - 5000",
            chat_id=call.message.chat.id, message_id=call.message.message_id
        )
        return

    # itemkonfirmasi_ya -> commit beneran ke sheet
    items = pending['items_final']
    pakai_kas = pending.get('sumber_dana') == 'kas'
    bot.edit_message_text("⚙️ Menyimpan item...", chat_id=call.message.chat.id, message_id=call.message.message_id)
    if pakai_kas:
        sukses = catat_ke_kas_multi(pending['spreadsheet_id'], items, "Keluar", tanggal_custom=pending.get('tanggal_custom'))
        if sukses:
            total_item = sum(h for _, h in items)
            catat_ke_sheets(pending['spreadsheet_id'], pending['keterangan'], total_item, False,
                             "Kas", "Kas Keluar", tanggal_custom=pending.get('tanggal_custom'))
    else:
        sukses = catat_ke_sheets_multi(pending['spreadsheet_id'], items, False, pending['tipe_dompet'],
                                        pending['kategori'], tanggal_custom=pending.get('tanggal_custom'))
    if sukses:
        total_item = sum(h for _, h in items)
        daftar = "\n".join(f"  • {n}: Rp {h:,.0f}" for n, h in items)
        sumber_info = " (dari Kas)" if pakai_kas else ""
        bot.edit_message_text(f"✅ {len(items)} item dicatat!{sumber_info}\n{daftar}\n💰 Total: Rp {total_item:,.0f}", chat_id=call.message.chat.id, message_id=call.message.message_id)
    else:
        bot.edit_message_text("❌ Gagal mencatat.", chat_id=call.message.chat.id, message_id=call.message.message_id)
    user_states[user_id] = 'IDLE'
    temp_data[user_id].pop('pending_pengeluaran', None)

@bot.callback_query_handler(func=lambda call: call.data in ['itemchoice_ya', 'itemchoice_tidak'])
def handle_item_choice(call):
    user_id = call.from_user.id
    if user_states.get(user_id) != 'WAITING_PENGELUARAN_ITEM_CHOICE':
        bot.answer_callback_query(call.id, "Sesi sudah kedaluwarsa.")
        return

    pending = temp_data.get(user_id, {}).get('pending_pengeluaran')
    if not pending:
        bot.answer_callback_query(call.id, "Data tidak ditemukan, silakan ulangi command-nya.")
        user_states[user_id] = 'IDLE'
        return

    bot.answer_callback_query(call.id)
    pakai_kas = pending.get('sumber_dana') == 'kas'

    if call.data == 'itemchoice_tidak':
        bot.edit_message_text("⚙️ Menyimpan...", chat_id=call.message.chat.id, message_id=call.message.message_id)
        if pakai_kas:
            sukses = catat_ke_kas(pending['spreadsheet_id'], "", "Keluar", pending['nominal'],
                                   keterangan=pending['keterangan'], tanggal_custom=pending.get('tanggal_custom'))
            if sukses:
                # Ikut ditulis ke Data (ledger terpadu), Dompet="Kas" supaya Saldo Cash/Cashless
                # pribadi otomatis tidak ikut berubah (formula G/H cuma cek Dompet="Cash"/"Cashless").
                catat_ke_sheets(pending['spreadsheet_id'], pending['keterangan'], pending['nominal'], False,
                                 "Kas", "Kas Keluar", tanggal_custom=pending.get('tanggal_custom'))
        else:
            sukses = catat_ke_sheets(pending['spreadsheet_id'], pending['keterangan'], pending['nominal'], False,
                                      pending['tipe_dompet'], pending['kategori'], tanggal_custom=pending.get('tanggal_custom'))
        if sukses:
            sumber_info = "💵 Sumber: Kas" if pakai_kas else f"💼 Dompet: {pending['tipe_dompet']}\n📂 Kategori: {pending['kategori']}"
            bot.edit_message_text(
                f"✅ Berhasil dicatat!\n📌 {pending['keterangan']}\n{sumber_info}\n💰 Rp {pending['nominal']:,.0f} (🔴)",
                chat_id=call.message.chat.id, message_id=call.message.message_id
            )
        else:
            bot.edit_message_text("❌ Gagal mencatat.", chat_id=call.message.chat.id, message_id=call.message.message_id)
        user_states[user_id] = 'IDLE'
        temp_data[user_id].pop('pending_pengeluaran', None)
        return

    # itemchoice_ya -> JANGAN langsung catat, tampilkan dulu daftar item hasil bacaan AI buat dikonfirmasi
    items_ai = pending.get('items_ai') or []
    if items_ai:
        pending['items_final'] = items_ai
        user_states[user_id] = 'WAITING_ITEM_KONFIRMASI'
        bot.edit_message_text(
            _teks_konfirmasi_item(items_ai, pakai_kas),
            chat_id=call.message.chat.id, message_id=call.message.message_id,
            reply_markup=_markup_konfirmasi_item(), parse_mode="Markdown"
        )
        return

    # AI tidak berhasil uraikan item (atau ini dari input teks) -> minta user ketik manual
    user_states[user_id] = 'WAITING_PENGELUARAN_ITEM_LIST'
    bot.edit_message_text(
        "📝 Ketik daftar item, satu per baris, format:\nnama - harga\n\nContoh:\nNasi goreng - 25000\nEs teh - 5000",
        chat_id=call.message.chat.id, message_id=call.message.message_id
    )


# --- TEXT HANDLER ---
@bot.message_handler(content_types=['text'])
def handle_text(message):
    user_id = message.from_user.id
    state = user_states.get(user_id, 'IDLE')
    teks = message.text.strip()

    if state == 'STOPPED': return

    if state == 'WAITING_LINK':
        match = re.search(r'/d/([a-zA-Z0-9-_]+)', teks)
        if match:
            spreadsheet_id = match.group(1)
            try:
                gc.open_by_key(spreadsheet_id)
            except Exception:
                bot.reply_to(message, "❌ Gagal mengakses Google Sheets. Pastikan aksesnya diset 'Anyone with the link can edit'.")
                return

            pesan_loading = bot.reply_to(message, "⚙️ Menyusun sheet...")
            try:
                bangun_dashboard(spreadsheet_id)
                simpan_link_user(user_id, spreadsheet_id)
                user_states[user_id] = 'IDLE'
                bot.edit_message_text("✅ Setup selesai! Tab Data & Dashboard sudah siap.\nMau tambah fitur Utang/Piutang atau Kas? Jalankan /setutangpiutang atau /setkas kapan saja.",
                                       chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
            except Exception as e:
                bot.edit_message_text(f"❌ Gagal setup Google Sheets: {e}", chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
        else:
            bot.reply_to(message, "❌ Link tidak valid.")
        return

    if state in ('WAITING_UTANG_DUPLICATE_CHOICE', 'WAITING_BAYAR_PILIH_BARIS', 'WAITING_EDIT_UTANG_PILIH_BARIS', 'WAITING_PENGELUARAN_ITEM_CHOICE', 'WAITING_PENGELUARAN_SUMBER_CHOICE', 'WAITING_ITEM_KONFIRMASI'):
        bot.reply_to(message, "👆 Silakan tap salah satu tombol di pesan sebelumnya dulu ya, atau tunggu sesinya kedaluwarsa lalu ulangi command-nya.")
        return

    if state == 'WAITING_KAS_MASUK':
        spreadsheet_id = ambil_link_user(user_id)
        if not spreadsheet_id:
            bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
            return
        if not cek_sheet_ada(spreadsheet_id, "Kas"):
            bot.reply_to(message, "⚠️ Tab Kas belum diaktifkan. Jalankan /setkas dulu.")
            user_states[user_id] = 'IDLE'
            return

        tanggal_custom, teks_sisa = ekstrak_tanggal_manual(teks)
        baris_list = [b for b in teks_sisa.strip().split('\n') if b.strip()]

        # Mode BATCH: lebih dari satu baris -> tiap baris = satu orang (mis. "Budi 20000\nAni 20000")
        if len(baris_list) > 1:
            daftar = parse_daftar_item(teks_sisa)
            if not daftar:
                bot.reply_to(message, "❌ Tidak ada data yang terbaca. Format tiap baris: nama nominal (mis. `Budi 20000`)")
                return
            berhasil, gagal = [], []
            for nama, nominal in daftar:
                if catat_ke_kas(spreadsheet_id, nama, "Masuk", nominal, tanggal_custom=tanggal_custom):
                    catat_ke_sheets(spreadsheet_id, f"Kas Masuk: {nama}", nominal, True, "Kas", "Kas Masuk", tanggal_custom=tanggal_custom)
                    berhasil.append((nama, nominal))
                else:
                    gagal.append(nama)
            total = sum(n for _, n in berhasil)
            daftar_teks = "\n".join(f"  • {n}: Rp {h:,.0f}" for n, h in berhasil)
            pesan = f"✅ {len(berhasil)} orang dicatat! (📥 Kas Masuk)\n{daftar_teks}\n💰 Total: Rp {total:,.0f}"
            if gagal:
                pesan += f"\n⚠️ Gagal mencatat: {', '.join(gagal)}"
            bot.reply_to(message, pesan)
            user_states[user_id] = 'IDLE'
            return

        # Mode SATU ORANG (perilaku lama, tetap dipertahankan untuk input satu baris)
        match_angka = re.findall(r'[\d\.]+', teks_sisa)
        if not match_angka:
            bot.reply_to(message, "❌ Nominal angka tidak terbaca.")
            return
        nominal_input = float(match_angka[-1].replace('.', ''))

        keterangan_bersih = re.sub(r'[\d\.]+', '', teks_sisa)
        keterangan_bersih = re.sub(r'\b(cash|tunai|cashless|qris|transfer|bca|gopay|ovo)\b', '', keterangan_bersih, flags=re.IGNORECASE).strip("+ ").title()
        nama = ekstrak_nama_kas(keterangan_bersih)

        if catat_ke_kas(spreadsheet_id, nama, "Masuk", nominal_input, tanggal_custom=tanggal_custom):
            # Ikut ditulis ke Data juga (ledger terpadu), tapi Dompet="Kas" (bukan Cash/Cashless)
            # supaya Saldo Cash/Cashless pribadi otomatis tidak ikut berubah, dan kategori
            # "Kas Masuk" sudah dikecualikan dari Total Pemasukan di Dashboard.
            catat_ke_sheets(spreadsheet_id, f"Kas Masuk: {nama}", nominal_input, True, "Kas", "Kas Masuk", tanggal_custom=tanggal_custom)
            bot.reply_to(message, f"✅ Kas dicatat!\n📌 {nama}\n💰 Rp {nominal_input:,.0f} (📥 Kas Masuk)")
            user_states[user_id] = 'IDLE'
        else:
            bot.reply_to(message, "❌ Gagal mencatat ke tab Kas.")
        return

    if state == 'WAITING_NAMA_UTANG_MANUAL':
        pending = temp_data.get(user_id, {}).get('pending_foto')
        if not pending:
            bot.reply_to(message, "⚠️ Data foto sebelumnya tidak ditemukan, silakan ulangi dari awal command-nya.")
            user_states[user_id] = 'IDLE'
            return
        nama = teks.strip()
        if not nama:
            bot.reply_to(message, "❌ Nama tidak boleh kosong. Coba balas lagi dengan nama orang/layanan terkait.")
            return
        if pending['aksi'] == 'baru':
            proses_utang_baru(bot, message, user_id, pending['spreadsheet_id'], nama, pending['jenis'], pending['nominal'], pending['tipe_dompet'], tanggal_custom=pending.get('tanggal_custom'))
        else:
            proses_pembayaran_utang(bot, message, user_id, pending['spreadsheet_id'], nama, pending['jenis'], pending['nominal'], pending['tipe_dompet'], tanggal_custom=pending.get('tanggal_custom'))
        temp_data[user_id].pop('pending_foto', None)
        return

    if state == 'WAITING_EDIT_UTANG_NAMA':
        spreadsheet_id = temp_data.get(user_id, {}).get('edit_spreadsheet_id')
        if not spreadsheet_id:
            bot.reply_to(message, "⚠️ Sesi tidak ditemukan, silakan ulangi command-nya.")
            user_states[user_id] = 'IDLE'
            return
        nama = teks.strip()
        sheet = None
        kandidat = []
        try:
            sh = gc.open_by_key(spreadsheet_id)
            sheet = sh.worksheet("Utang Piutang")
            kandidat = cari_semua_baris_by_nama(sheet, nama)
        except Exception as e:
            print(f"Tab Utang Piutang tidak ditemukan saat /edithutang: {e}")

        if not kandidat:
            bot.reply_to(message, f"❌ Tidak ditemukan data atas nama '{nama}' di Buku Utang & Piutang.")
            user_states[user_id] = 'IDLE'
            return

        field = temp_data[user_id].get('edit_field', 'jumlah_awal')
        label_field = "Jumlah Awal" if field == 'jumlah_awal' else "Telah Dibayar"

        if len(kandidat) == 1:
            row_idx = kandidat[0]
            row = sheet.row_values(row_idx)
            nilai_sekarang = parse_angka_sheet(row[3] if field == 'jumlah_awal' else row[4])
            temp_data[user_id]['edit_row_idx'] = row_idx
            user_states[user_id] = 'WAITING_EDIT_UTANG_NILAI_BARU'
            bot.reply_to(message, f"📋 Data ditemukan: {row[1]} ({row[2]}) - {label_field} saat ini: Rp {nilai_sekarang:,.0f}\nKetik nilai {label_field} yang benar:")
            return

        temp_data[user_id]['edit_kandidat'] = kandidat
        user_states[user_id] = 'WAITING_EDIT_UTANG_PILIH_BARIS'
        markup = InlineKeyboardMarkup()
        for idx in kandidat[:8]:
            row = sheet.row_values(idx)
            tanggal = row[0][:10] if row[0] else f"Baris {idx}"
            markup.row(InlineKeyboardButton(f"{tanggal} - {row[2]} - Rp{parse_angka_sheet(row[3]):,.0f} ({row[5]})", callback_data=f"editrow_{idx}"))
        bot.reply_to(message, f"Ditemukan {len(kandidat)} data atas nama '{nama}'. Pilih yang mana:", reply_markup=markup)
        return

    if state == 'WAITING_EDIT_UTANG_NILAI_BARU':
        spreadsheet_id = temp_data.get(user_id, {}).get('edit_spreadsheet_id')
        row_idx = temp_data.get(user_id, {}).get('edit_row_idx')
        field = temp_data.get(user_id, {}).get('edit_field', 'jumlah_awal')
        if not spreadsheet_id or not row_idx:
            bot.reply_to(message, "⚠️ Sesi tidak ditemukan, silakan ulangi command-nya.")
            user_states[user_id] = 'IDLE'
            return
        match_angka = re.findall(r'[\d\.]+', teks)
        if not match_angka:
            bot.reply_to(message, "❌ Nilai angka tidak terbaca, coba lagi.")
            return
        nilai_baru = float(match_angka[-1].replace('.', ''))
        ok, jumlah_awal, telah_dibayar, status = edit_nilai_utang_piutang(spreadsheet_id, row_idx, field, nilai_baru)
        if ok:
            bot.reply_to(message, f"✅ Berhasil dikoreksi!\n💰 Jumlah Awal: Rp {jumlah_awal:,.0f}\n💵 Telah Dibayar: Rp {telah_dibayar:,.0f}\n📌 Status: {status}")
        else:
            bot.reply_to(message, "❌ Gagal mengoreksi data.")
        user_states[user_id] = 'IDLE'
        temp_data[user_id].pop('edit_row_idx', None)
        return

    if state == 'WAITING_PENGELUARAN_ITEM_LIST':
        pending = temp_data.get(user_id, {}).get('pending_pengeluaran')
        if not pending:
            bot.reply_to(message, "⚠️ Sesi tidak ditemukan, silakan ulangi /pengeluaran.")
            user_states[user_id] = 'IDLE'
            return
        items = parse_daftar_item(teks)
        if not items:
            bot.reply_to(message, "❌ Tidak ada item yang terbaca. Format tiap baris: nama - harga\nCoba lagi:")
            return

        # Jangan langsung catat - tampilkan dulu buat dikonfirmasi
        pending['items_final'] = items
        pakai_kas = pending.get('sumber_dana') == 'kas'
        user_states[user_id] = 'WAITING_ITEM_KONFIRMASI'
        bot.reply_to(message, _teks_konfirmasi_item(items, pakai_kas), reply_markup=_markup_konfirmasi_item(), parse_mode="Markdown")
        return

    if state == 'WAITING_SPLIT_BILL_DETAIL':
        data_struk = temp_data.get(user_id, {})
        raw_struk = data_struk.get('raw_struk', '')
        bot.reply_to(message, "🧮 Menghitung rincian split bill...")
        try:
            prompt = f"Struk:\n{raw_struk}\n\nPermintaan:\n\"{teks}\"\n\nHitung dan berikan rincian pembagian dengan jelas."
            response = client.models.generate_content(model='gemini-3.6-flash', contents=[prompt])
            bot.reply_to(message, f"🧾 Hasil Split Bill:\n\n{response.text.strip()}")
            user_states[user_id] = 'IDLE'
        except Exception as e:
            bot.reply_to(message, f"❌ Error: {e}")
        return

    valid_states = ['WAITING_SALDO_AWAL', 'WAITING_ADJUST', 'WAITING_PENGELUARAN', 'WAITING_PEMASUKAN']
    utang_states = ['WAITING_UTANG', 'WAITING_PIUTANG', 'WAITING_BAYAR_UTANG', 'WAITING_TERIMA_PIUTANG']

    if state in utang_states:
        spreadsheet_id = ambil_link_user(user_id)
        if not spreadsheet_id:
            bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
            return

        tanggal_custom, teks = ekstrak_tanggal_manual(teks)

        match_angka = re.findall(r'[\d\.]+', teks)
        if not match_angka:
            bot.reply_to(message, "❌ Nominal angka tidak terbaca.")
            return
        nominal_input = float(match_angka[-1].replace('.', ''))

        teks_lower = teks.lower()
        if "cashless" in teks_lower:
            tipe_dompet = "Cashless"
        elif "cash" in teks_lower or "tunai" in teks_lower:
            tipe_dompet = "Cash"
        else:
            tipe_dompet = "Cashless"

        keterangan_bersih = re.sub(r'[\d\.]+', '', teks)
        keterangan_bersih = re.sub(r'\b(cash|tunai|cashless|qris|transfer|bca|gopay|ovo)\b', '', keterangan_bersih, flags=re.IGNORECASE).strip("+ ").title()
        nama = ekstrak_nama_utang(keterangan_bersih)

        if state == 'WAITING_UTANG':
            proses_utang_baru(bot, message, user_id, spreadsheet_id, nama, 'Utang', nominal_input, tipe_dompet, tanggal_custom=tanggal_custom)
        elif state == 'WAITING_PIUTANG':
            proses_utang_baru(bot, message, user_id, spreadsheet_id, nama, 'Piutang', nominal_input, tipe_dompet, tanggal_custom=tanggal_custom)
        elif state == 'WAITING_BAYAR_UTANG':
            proses_pembayaran_utang(bot, message, user_id, spreadsheet_id, nama, 'Utang', nominal_input, tipe_dompet, tanggal_custom=tanggal_custom)
        elif state == 'WAITING_TERIMA_PIUTANG':
            proses_pembayaran_utang(bot, message, user_id, spreadsheet_id, nama, 'Piutang', nominal_input, tipe_dompet, tanggal_custom=tanggal_custom)
        return

    if state in valid_states:
        spreadsheet_id = ambil_link_user(user_id)
        if not spreadsheet_id:
            bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
            return

        tanggal_custom, teks = ekstrak_tanggal_manual(teks)

        match_angka = re.findall(r'[\d\.]+', teks)
        if not match_angka:
            bot.reply_to(message, "❌ Nominal angka tidak terbaca.")
            return

        nominal_input = float(match_angka[-1].replace('.', ''))
        
        teks_lower = teks.lower()
        # Deteksi otomatis tipe dompet. PENTING: cek 'cashless' dulu karena kata 'cash'
        # adalah substring dari 'cashless' - kalau urutannya dibalik, semua teks yang
        # menyebut 'cashless' akan salah kebaca sebagai 'Cash'.
        if "cashless" in teks_lower:
            tipe_dompet = "Cashless"
        elif "cash" in teks_lower or "tunai" in teks_lower:
            tipe_dompet = "Cash"
        else:
            tipe_dompet = "Cashless"

        keterangan_bersih = re.sub(r'[\d\.]+', '', teks)
        keterangan_bersih = re.sub(r'\b(cash|tunai|cashless|qris|transfer|bca|gopay|ovo)\b', '', keterangan_bersih, flags=re.IGNORECASE).strip("+ ").title()

        if state == 'WAITING_SALDO_AWAL':
            keterangan = f"Saldo Awal ({tipe_dompet})"
            is_pemasukan, kategori, nominal = True, "Saldo Awal", nominal_input

        elif state == 'WAITING_ADJUST':
            saldo_sheet = ambil_saldo_terakhir(spreadsheet_id, tipe_dompet)
            selisih = nominal_input - saldo_sheet
            if abs(selisih) < 1:  # toleransi pembulatan, nilai rupiah selalu bulat
                bot.reply_to(message, f"⚖️ Saldo {tipe_dompet} di Sheets sudah sama persis (Rp 0 selisih).")
                user_states[user_id] = 'IDLE'
                return
            elif selisih > 0:
                keterangan, is_pemasukan, kategori, nominal = f"Penyesuaian Saldo {tipe_dompet} (+)", True, "Pemasukan", selisih
            else:
                keterangan, is_pemasukan, kategori, nominal = f"Penyesuaian Saldo {tipe_dompet} (-)", False, "Umum / Lainnya", abs(selisih)

        elif state == 'WAITING_PEMASUKAN':
            is_pemasukan, kategori, nominal = True, "Pemasukan", nominal_input
            keterangan = keterangan_bersih or 'Pemasukan'

        else:  # WAITING_PENGELUARAN -> jangan langsung ditulis, tanya dulu sumber dana & mau diuraikan per item atau tidak
            kategori = "Umum / Lainnya"
            keterangan = keterangan_bersih or 'Pengeluaran'
            if any(k in teks_lower for k in ["makan", "minum"]): kategori = "Makanan / Kuliner"
            elif any(k in teks_lower for k in ["bensin", "ojol"]): kategori = "Transportasi"

            pending = {
                'spreadsheet_id': spreadsheet_id, 'nominal': nominal_input, 'keterangan': keterangan,
                'tipe_dompet': tipe_dompet, 'kategori': kategori, 'tanggal_custom': tanggal_custom,
                'items_ai': []  # kosong karena ini dari teks, bukan foto struk
            }
            tampilkan_pilihan_lanjutan_pengeluaran(bot, message, user_id, pending)
            return

        if catat_ke_sheets(spreadsheet_id, keterangan, nominal, is_pemasukan, tipe_dompet, kategori, tanggal_custom=tanggal_custom):
            icon = "🟢" if is_pemasukan else "🔴"
            if state == 'WAITING_ADJUST':
                bot.reply_to(message, f"⚖️ Saldo {tipe_dompet} Disesuaikan!\nTarget: Rp {nominal_input:,.0f}\nKoreksi: Rp {nominal:,.0f} ({icon})")
            else:
                bot.reply_to(message, f"✅ Berhasil dicatat!\n📌 {keterangan}\n💼 Dompet: `{tipe_dompet}`\n📂 Kategori: `{kategori}`\n💰 Rp {nominal:,.0f} ({icon})", parse_mode="Markdown")
            user_states[user_id] = 'IDLE'
        else:
            bot.reply_to(message, "❌ Gagal mencatat ke Google Sheets.")

# --- PHOTO HANDLER ---
@bot.message_handler(content_types=['photo'])
def handle_photo(message):
    user_id = message.from_user.id
    state = user_states.get(user_id, 'IDLE')
    if state == 'STOPPED': return
    
    if state == 'WAITING_SPLIT_BILL_FOTO':
        pesan_loading = bot.reply_to(message, "🔍 Membaca foto struk...")
        path_foto = None
        try:
            file_info = bot.get_file(message.photo[-1].file_id)
            downloaded_file = bot.download_file(file_info.file_path)
            # Nama file unik per user & pesan agar tidak bentrok saat ada beberapa
            # user mengirim foto bersamaan (TeleBot default memproses tiap update
            # di thread terpisah).
            path_foto = f"temp_split_{user_id}_{message.message_id}.jpg"
            with open(path_foto, 'wb') as f: f.write(downloaded_file)
            img = Image.open(path_foto)

            response = client.models.generate_content(
                model='gemini-3.6-flash',
                contents=[img, "Ambil daftar menu, harga, subtotal, diskon, dan total akhir dari struk ini."]
            )
            raw_struk = response.text.strip()

            if user_id not in temp_data: temp_data[user_id] = {}
            temp_data[user_id]['raw_struk'] = raw_struk
            user_states[user_id] = 'WAITING_SPLIT_BILL_DETAIL'

            bot.edit_message_text(f"📋 Ringkasan Struk:\n\n{raw_struk}\n\n💬 Silakan chat siapa saja yang patungan!",
                                   chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
            if os.path.exists(path_foto): os.remove(path_foto)
            return
        except Exception as e:
            bot.edit_message_text(f"❌ Gagal membaca foto: {e}", chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
            if path_foto and os.path.exists(path_foto): os.remove(path_foto)
            return

    if state in ('WAITING_UTANG', 'WAITING_PIUTANG', 'WAITING_BAYAR_UTANG', 'WAITING_TERIMA_PIUTANG'):
        spreadsheet_id = ambil_link_user(user_id)
        if not spreadsheet_id:
            bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
            return

        pesan_loading = bot.reply_to(message, "🔍 Membaca foto tagihan/utang...")
        path_foto = None
        try:
            file_info = bot.get_file(message.photo[-1].file_id)
            downloaded_file = bot.download_file(file_info.file_path)
            path_foto = f"temp_utang_{user_id}_{message.message_id}.jpg"
            with open(path_foto, 'wb') as f: f.write(downloaded_file)
            img = Image.open(path_foto)

            # Tanggal manual: prioritas dari caption foto (kalau user ketik), baru fallback AI baca dari gambar
            caption = message.caption or ""
            tanggal_caption, _ = ekstrak_tanggal_manual(caption)

            prompt_utang_ai = (
                "Analisis foto tagihan/struk/screenshot terkait utang-piutang ini "
                "(mis. tagihan paylater, screenshot transfer, catatan tulisan tangan). "
                "Berikan informasi dengan format persis:\n"
                "NOMINAL: [hanya angka total, misal 296915]\n"
                "NAMA: [nama orang/merchant/layanan terkait, misal 'Budi' atau 'Paylater Shopee'. Jika tidak yakin, tulis KOSONG]\n"
                "DOMPET: [CASHLESS jika lewat aplikasi/bank digital, atau CASH jika tunai. Default CASHLESS jika tidak jelas]\n"
                "TANGGAL: [tanggal transaksi/tagihan kalau terlihat di foto, format YYYY-MM-DD, atau tulis KOSONG]"
            )
            response = client.models.generate_content(model='gemini-3.6-flash', contents=[img, prompt_utang_ai])
            hasil_ai = response.text.strip()
            print(f"Debug AI Response (utang/piutang):\n{hasil_ai}")

            nominal_match = re.search(r'NOMINAL:\s*([\d\.]+)', hasil_ai)
            nama_match = re.search(r'NAMA:\s*(.*)', hasil_ai)
            dompet_match = re.search(r'DOMPET:\s*(CASH|CASHLESS)', hasil_ai, re.IGNORECASE)

            nominal_input = float(nominal_match.group(1).replace('.', '')) if nominal_match else 0
            nama_ai = nama_match.group(1).strip() if nama_match else ""
            tipe_dompet = dompet_match.group(1).capitalize() if dompet_match else "Cashless"
            tanggal_custom = tanggal_caption or parse_tanggal_ai(hasil_ai)

            if os.path.exists(path_foto): os.remove(path_foto)

            if nominal_input <= 0:
                bot.edit_message_text(f"❌ Gagal mendeteksi nominal pada foto.\nRespons AI:\n{hasil_ai}",
                                       chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
                user_states[user_id] = 'IDLE'
                return

            jenis = 'Utang' if state in ('WAITING_UTANG', 'WAITING_BAYAR_UTANG') else 'Piutang'
            aksi = 'baru' if state in ('WAITING_UTANG', 'WAITING_PIUTANG') else 'bayar'

            if not nama_ai or nama_ai.upper() == "KOSONG":
                # AI tidak yakin nama-nya -> minta user ketik manual via chat
                if user_id not in temp_data: temp_data[user_id] = {}
                temp_data[user_id]['pending_foto'] = {
                    'aksi': aksi, 'jenis': jenis, 'nominal': nominal_input,
                    'tipe_dompet': tipe_dompet, 'spreadsheet_id': spreadsheet_id, 'tanggal_custom': tanggal_custom
                }
                user_states[user_id] = 'WAITING_NAMA_UTANG_MANUAL'
                bot.edit_message_text(f"🔍 Nominal terbaca: Rp {nominal_input:,.0f}\n❓ Nama tidak terbaca jelas dari foto. Balas pesan ini dengan nama orang/layanan terkait (mis. 'Budi' atau 'Paylater').",
                                       chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
                return

            # proses_utang_baru/proses_pembayaran_utang kirim pesan hasil akhirnya sendiri (reply_to
            # message asli), jadi pesan loading ini dihapus dulu supaya tidak ada 2 pesan menumpuk.
            bot.delete_message(pesan_loading.chat.id, pesan_loading.message_id)
            if aksi == 'baru':
                proses_utang_baru(bot, message, user_id, spreadsheet_id, nama_ai, jenis, nominal_input, tipe_dompet, tanggal_custom=tanggal_custom)
            else:
                proses_pembayaran_utang(bot, message, user_id, spreadsheet_id, nama_ai, jenis, nominal_input, tipe_dompet, tanggal_custom=tanggal_custom)
            return

        except Exception as e:
            print(f"Error foto utang/piutang: {e}")
            bot.edit_message_text(f"❌ Gagal memproses foto: {e}", chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
            if path_foto and os.path.exists(path_foto): os.remove(path_foto)
            return

    if state == 'WAITING_ADJUST':
        spreadsheet_id = ambil_link_user(user_id)
        if not spreadsheet_id:
            bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
            return

        pesan_loading = bot.reply_to(message, "🔍 Membaca saldo dari foto...")
        path_foto = None
        try:
            file_info = bot.get_file(message.photo[-1].file_id)
            downloaded_file = bot.download_file(file_info.file_path)
            path_foto = f"temp_adjust_{user_id}_{message.message_id}.jpg"
            with open(path_foto, 'wb') as f: f.write(downloaded_file)
            img = Image.open(path_foto)

            prompt_adjust_ai = (
                "Analisis foto ini. Ini kemungkinan screenshot total saldo dari aplikasi bank digital/e-wallet "
                "(mis. SeaBank, GoPay, OVO, ShopeePay, BCA mobile, dll), atau foto uang tunai fisik. "
                "Berikan informasi dengan format persis:\n"
                "NOMINAL: [angka total saldo saat ini, misal 199474]\n"
                "DOMPET: [CASHLESS jika ini screenshot aplikasi/bank digital, atau CASH jika ini foto uang fisik]"
            )
            response = client.models.generate_content(model='gemini-3.6-flash', contents=[img, prompt_adjust_ai])
            hasil_ai = response.text.strip()
            print(f"Debug AI Response (adjust saldo):\n{hasil_ai}")

            nominal_match = re.search(r'NOMINAL:\s*([\d\.]+)', hasil_ai)
            dompet_match = re.search(r'DOMPET:\s*(CASH|CASHLESS)', hasil_ai, re.IGNORECASE)

            nominal_input = float(nominal_match.group(1).replace('.', '')) if nominal_match else 0
            tipe_dompet = dompet_match.group(1).capitalize() if dompet_match else "Cashless"

            if os.path.exists(path_foto): os.remove(path_foto)

            if nominal_input <= 0:
                bot.edit_message_text(f"❌ Gagal mendeteksi nominal saldo pada foto.\nRespons AI:\n{hasil_ai}",
                                       chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
                user_states[user_id] = 'IDLE'
                return

            saldo_sheet = ambil_saldo_terakhir(spreadsheet_id, tipe_dompet)
            selisih = nominal_input - saldo_sheet
            if abs(selisih) < 1:
                bot.edit_message_text(f"⚖️ Saldo {tipe_dompet} di Sheets sudah sama persis (Rp 0 selisih).",
                                       chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
                user_states[user_id] = 'IDLE'
                return
            elif selisih > 0:
                keterangan, is_pemasukan, kategori, nominal = f"Penyesuaian Saldo {tipe_dompet} (+)", True, "Pemasukan", selisih
            else:
                keterangan, is_pemasukan, kategori, nominal = f"Penyesuaian Saldo {tipe_dompet} (-)", False, "Umum / Lainnya", abs(selisih)

            if catat_ke_sheets(spreadsheet_id, keterangan, nominal, is_pemasukan, tipe_dompet, kategori):
                icon = "🟢" if is_pemasukan else "🔴"
                bot.edit_message_text(f"⚖️ Saldo {tipe_dompet} Disesuaikan!\nTarget: Rp {nominal_input:,.0f}\nKoreksi: Rp {nominal:,.0f} ({icon})",
                                       chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
                user_states[user_id] = 'IDLE'
            else:
                bot.edit_message_text("❌ Gagal mencatat ke Google Sheets.", chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
            return
        except Exception as e:
            print(f"Error foto adjust saldo: {e}")
            bot.edit_message_text(f"❌ Gagal memproses foto: {e}", chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
            if path_foto and os.path.exists(path_foto): os.remove(path_foto)
            return

    if state == 'WAITING_PENGELUARAN':
        spreadsheet_id = ambil_link_user(user_id)
        if not spreadsheet_id:
            bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
            return

        pesan_loading = bot.reply_to(message, "🔍 Membaca struk pengeluaran...")
        path_foto = None
        try:
            file_info = bot.get_file(message.photo[-1].file_id)
            downloaded_file = bot.download_file(file_info.file_path)
            path_foto = f"temp_pengeluaran_{user_id}_{message.message_id}.jpg"
            with open(path_foto, 'wb') as f: f.write(downloaded_file)
            img = Image.open(path_foto)

            caption = message.caption or ""
            tanggal_caption, _ = ekstrak_tanggal_manual(caption)

            prompt_pengeluaran_ai = (
                "Analisis foto struk/nota/screenshot pengeluaran ini. Berikan informasi dengan format PERSIS:\n"
                "NOMINAL: [total akhir yang dibayar, angka saja, misal 125000]\n"
                "KETERANGAN: [ringkasan singkat transaksi, misal 'Belanja di Indomaret']\n"
                "DOMPET: [CASHLESS jika dari aplikasi/bank digital/kartu, atau CASH jika tunai]\n"
                "TANGGAL: [tanggal transaksi pada struk kalau ada, format YYYY-MM-DD, atau tulis KOSONG]\n"
                "Kalau foto ini struk belanja dengan BEBERAPA item, tambahkan baris berikut untuk SETIAP item "
                "(nama barang & harga total item tsb, JANGAN sertakan subtotal/pajak/diskon/total sebagai item):\n"
                "ITEM: [nama item] | [harga, angka saja]"
            )
            response = client.models.generate_content(model='gemini-3.6-flash', contents=[img, prompt_pengeluaran_ai])
            hasil_ai = response.text.strip()
            print(f"Debug AI Response (pengeluaran):\n{hasil_ai}")

            nominal_match = re.search(r'NOMINAL:\s*([\d\.]+)', hasil_ai)
            ket_match = re.search(r'KETERANGAN:\s*(.*)', hasil_ai)
            dompet_match = re.search(r'DOMPET:\s*(CASH|CASHLESS)', hasil_ai, re.IGNORECASE)
            item_matches = re.findall(r'^ITEM:\s*(.+?)\s*\|\s*([\d\.]+)\s*$', hasil_ai, re.MULTILINE)

            nominal_input = float(nominal_match.group(1).replace('.', '')) if nominal_match else 0
            keterangan = ket_match.group(1).strip() if ket_match else "Transaksi Foto"
            tipe_dompet = dompet_match.group(1).capitalize() if dompet_match else "Cashless"
            tanggal_custom = tanggal_caption or parse_tanggal_ai(hasil_ai)

            items_ai = []
            for nama_item, harga_item in item_matches:
                nama_item = nama_item.strip()
                try:
                    harga_val = float(harga_item.replace('.', ''))
                except ValueError:
                    continue
                if nama_item and harga_val > 0:
                    items_ai.append((nama_item, harga_val))

            if os.path.exists(path_foto): os.remove(path_foto)

            if nominal_input <= 0:
                bot.edit_message_text(f"❌ Gagal mendeteksi nominal pada foto.\nRespons AI:\n{hasil_ai}",
                                       chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
                user_states[user_id] = 'IDLE'
                return

            ket_lower = keterangan.lower()
            kategori = "Umum / Lainnya"
            if any(k in ket_lower for k in ["makan", "minum"]): kategori = "Makanan / Kuliner"
            elif any(k in ket_lower for k in ["bensin", "ojol"]): kategori = "Transportasi"

            if user_id not in temp_data: temp_data[user_id] = {}
            pending = {
                'spreadsheet_id': spreadsheet_id, 'nominal': nominal_input, 'keterangan': keterangan,
                'tipe_dompet': tipe_dompet, 'kategori': kategori, 'tanggal_custom': tanggal_custom,
                'items_ai': items_ai
            }
            tampilkan_pilihan_lanjutan_pengeluaran(bot, message, user_id, pending, pesan_untuk_diedit=pesan_loading)
            return
        except Exception as e:
            print(f"Error foto pengeluaran: {e}")
            bot.edit_message_text(f"❌ Gagal memproses foto: {e}", chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
            if path_foto and os.path.exists(path_foto): os.remove(path_foto)
            return

    # Handle foto transaksi biasa / m-banking / saldo
    spreadsheet_id = ambil_link_user(user_id)
    if not spreadsheet_id:
        bot.reply_to(message, "⚠️ Setup /setlink Google Sheets dulu ya!")
        return

    pesan_loading = bot.reply_to(message, "🔍 Membaca gambar transaksi...")
    path_foto = None
    try:
        file_info = bot.get_file(message.photo[-1].file_id)
        downloaded_file = bot.download_file(file_info.file_path)
        # Nama file unik per user & pesan, alasan sama seperti di handle_split_bill di atas.
        path_foto = f"temp_trx_{user_id}_{message.message_id}.jpg"
        with open(path_foto, 'wb') as f: f.write(downloaded_file)
        img = Image.open(path_foto)

        caption = message.caption or ""
        tanggal_caption, _ = ekstrak_tanggal_manual(caption)

        prompt_ai = (
            "Analisis gambar ini. Apakah ini dompet digital / m-banking (seperti ShopeePay, BCA, GoPay, OVO, dll) atau uang tunai/cash? "
            "Berikan informasi dengan format persis:\n"
            "NOMINAL: [hanya angka total, misal 296915]\n"
            "DOMPET: [CASHLESS jika dari aplikasi/bank digital, atau CASH jika uang fisik]\n"
            "TIPE: [PEMASUKAN atau PENGELUARAN]\n"
            "KETERANGAN: [ringkasan singkat]\n"
            "TANGGAL: [tanggal transaksi kalau terlihat di gambar, format YYYY-MM-DD, atau tulis KOSONG]"
        )

        response = client.models.generate_content(
            model='gemini-3.6-flash', 
            contents=[img, prompt_ai]
        )
        hasil_ai = response.text.strip()
        print(f"Debug AI Response:\n{hasil_ai}")

        nominal_match = re.search(r'NOMINAL:\s*([\d\.]+)', hasil_ai)
        dompet_match = re.search(r'DOMPET:\s*(CASH|CASHLESS)', hasil_ai, re.IGNORECASE)
        tipe_match = re.search(r'TIPE:\s*(PEMASUKAN|PENGELUARAN)', hasil_ai, re.IGNORECASE)
        ket_match = re.search(r'KETERANGAN:\s*(.*)', hasil_ai)

        nominal_input = float(nominal_match.group(1).replace('.', '')) if nominal_match else 0
        tipe_dompet = dompet_match.group(1).capitalize() if dompet_match else "Cashless"
        tanggal_custom = tanggal_caption or parse_tanggal_ai(hasil_ai)
        
        # Logika khusus: Jika mode SALDO_AWAL atau PEMASUKAN, atau AI mendeteksi Pemasukan, jadikan True
        if state == 'WAITING_SALDO_AWAL' or state == 'WAITING_PEMASUKAN':
            is_pemasukan = True
        else:
            is_pemasukan = True if (tipe_match and "PEMASUKAN" in tipe_match.group(1).upper()) else False
        
        keterangan = ket_match.group(1).strip() if ket_match else f"Transaksi Foto"
        if state == 'WAITING_SALDO_AWAL':
            keterangan = f"Saldo Awal ({tipe_dompet})"
            tipe_dompet = "Cashless" # Karena screenshot e-wallet/m-banking pasti cashless

        kategori = "Umum / Lainnya"

        if nominal_input <= 0:
            bot.edit_message_text(f"❌ Gagal mendeteksi nominal pada foto.\nRespons AI:\n{hasil_ai}",
                                   chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
            if os.path.exists(path_foto): os.remove(path_foto)
            return

        if catat_ke_sheets(spreadsheet_id, keterangan, nominal_input, is_pemasukan, tipe_dompet, kategori, tanggal_custom=tanggal_custom):
            icon = "🟢" if is_pemasukan else "🔴"
            bot.edit_message_text(f"✅ Foto Terbaca!\n📌 {keterangan}\n💼 Dompet: {tipe_dompet}\n💰 Rp {nominal_input:,.0f} ({icon})",
                                   chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
            user_states[user_id] = 'IDLE'
        else:
            bot.edit_message_text("❌ Gagal mencatat ke Google Sheets.", chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
            
        if os.path.exists(path_foto): os.remove(path_foto)
    except Exception as e:
        print(f"Error foto transaksi: {e}")
        bot.edit_message_text(f"❌ Gagal memproses foto: {e}", chat_id=pesan_loading.chat.id, message_id=pesan_loading.message_id)
        if path_foto and os.path.exists(path_foto): os.remove(path_foto)

print("Bot Command System Active...")
bot.infinity_polling()