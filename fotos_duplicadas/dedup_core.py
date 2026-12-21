"""Núcleo do localizador de fotos duplicadas dentro de arquivos .zip.

Nada é extraído para o disco: cada foto é lida de dentro do zip direto para a
memória, recebe duas "impressões digitais" e uma miniatura, e o resultado fica
guardado num pequeno banco SQLite (_fotos_duplicadas.db) na pasta dos zips.
Assim uma análise interrompida continua de onde parou.

- Fotos idênticas: mesmo SHA-256 do conteúdo.
- Fotos parecidas: hashes perceptuais (pHash e dHash) com poucos bits de diferença.
"""

import csv
import datetime as dt
import hashlib
import io
import multiprocessing
import os
import shutil
import sqlite3
import threading
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps

try:  # fotos HEIC/HEIF do iPhone
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_OK = True
except Exception:  # pragma: no cover - depende da instalação
    HEIF_OK = False

Image.MAX_IMAGE_PIXELS = None  # panoramas grandes não são "bombas"

IMAGE_EXTS = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".gif", ".bmp",
              ".tif", ".tiff", ".webp"}
DB_NAME = "_fotos_duplicadas.db"
THUMB_SIZE = 240
BATCH_SIZE = 24
DEFAULT_THRESHOLD = 10


# ---------------------------------------------------------------------------
# Leitura dos zips
# ---------------------------------------------------------------------------

def is_photo(info: zipfile.ZipInfo) -> bool:
    if info.is_dir():
        return False
    name = info.filename
    base = name.rsplit("/", 1)[-1]
    if name.startswith("__MACOSX/") or base.startswith("._"):
        return False
    return os.path.splitext(base)[1].lower() in IMAGE_EXTS


def list_zips(folder: str) -> list[str]:
    return sorted(f for f in os.listdir(folder)
                  if f.lower().endswith(".zip") and os.path.isfile(os.path.join(folder, f)))


# ---------------------------------------------------------------------------
# Impressões digitais
# ---------------------------------------------------------------------------

def _dct_matrix(n: int = 32) -> np.ndarray:
    k = np.arange(n)[:, None]
    i = np.arange(n)[None, :]
    m = np.cos(np.pi * (2 * i + 1) * k / (2 * n))
    m[0] *= 1 / np.sqrt(2)
    return m * np.sqrt(2 / n)


_DCT = _dct_matrix()


def _bits_to_hex(bits: np.ndarray) -> str:
    return np.packbits(bits.astype(np.uint8)).tobytes().hex()


def phash(gray: Image.Image) -> str:
    a = np.asarray(gray.resize((32, 32), Image.LANCZOS), dtype=np.float64)
    d = _DCT @ a @ _DCT.T
    low = d[:8, :8].flatten()
    return _bits_to_hex(low > np.median(low[1:]))


def dhash(gray: Image.Image) -> str:
    a = np.asarray(gray.resize((9, 8), Image.LANCZOS), dtype=np.int16)
    return _bits_to_hex((a[:, 1:] > a[:, :-1]).flatten())


def _exif_info(im: Image.Image) -> tuple[str | None, int]:
    try:
        ex = im.getexif()
    except Exception:
        return None, 1
    taken = None
    try:
        taken = ex.get_ifd(0x8769).get(0x9003) or ex.get(0x0132)
    except Exception:
        taken = ex.get(0x0132)
    if taken:
        taken = str(taken).replace("\x00", "").strip() or None
    orient = ex.get(0x0112, 1)
    return taken, orient if isinstance(orient, int) else 1


def analyze_image(data: bytes) -> dict:
    sha = hashlib.sha256(data).hexdigest()
    im = Image.open(io.BytesIO(data))
    taken, orient = _exif_info(im)
    w, h = im.size
    if orient in (5, 6, 7, 8):
        w, h = h, w
    if im.format == "JPEG":  # decodifica já reduzido: bem mais rápido
        im.draft("RGB", (THUMB_SIZE * 2, THUMB_SIZE * 2))
    im = ImageOps.exif_transpose(im)
    rgb = im.convert("RGB")
    thumb = rgb.copy()
    thumb.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.LANCZOS)
    buf = io.BytesIO()
    thumb.save(buf, "JPEG", quality=82)
    gray = rgb.convert("L")
    return {"sha256": sha, "phash": phash(gray), "dhash": dhash(gray),
            "width": w, "height": h, "taken": taken, "thumb": buf.getvalue()}


def _process_batch(zip_path: str, items: list[tuple[str, int, int]]):
    """Executado em processos separados (usa todos os núcleos do computador)."""
    out = []
    with zipfile.ZipFile(zip_path) as zf:
        for name, crc, size in items:
            rec = {"name": name, "crc": crc, "size": size}
            try:
                rec.update(analyze_image(zf.read(name)))
            except Exception as e:
                rec["error"] = f"{type(e).__name__}: {e}"[:300]
            out.append(rec)
    return os.path.basename(zip_path), out


def load_full_image(folder: str, zip_name: str, name: str) -> Image.Image:
    with zipfile.ZipFile(os.path.join(folder, zip_name)) as zf:
        data = zf.read(name)
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    return im.convert("RGB")


# ---------------------------------------------------------------------------
# Catálogo (SQLite)
# ---------------------------------------------------------------------------

@dataclass
class Photo:
    id: int
    zip: str
    name: str
    size: int
    sha256: str
    phash: int
    dhash: int
    width: int
    height: int
    taken: str | None
    marked: bool
    reviewed: bool = False

    @property
    def basename(self) -> str:
        return self.name.rsplit("/", 1)[-1]

    @property
    def subfolder(self) -> str:
        return self.name.rsplit("/", 1)[0] if "/" in self.name else ""

    @property
    def taken_display(self) -> str:
        t = self.taken or ""
        try:
            d = dt.datetime.strptime(t[:19], "%Y:%m:%d %H:%M:%S")
            return d.strftime("%d/%m/%Y %H:%M")
        except ValueError:
            return t


@dataclass
class Group:
    photos: list[Photo]  # a primeira é a sugerida para manter
    exact: bool

    @property
    def marked_count(self) -> int:
        return sum(p.marked for p in self.photos)

    @property
    def all_marked(self) -> bool:
        return all(p.marked for p in self.photos)

    @property
    def reviewed(self) -> bool:
        return all(p.reviewed for p in self.photos)


class Catalog:
    def __init__(self, folder: str):
        self.folder = folder
        self.path = os.path.join(folder, DB_NAME)
        self.lock = threading.RLock()
        self.con = sqlite3.connect(self.path, check_same_thread=False)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("""
            CREATE TABLE IF NOT EXISTS photos(
                id INTEGER PRIMARY KEY, zip TEXT NOT NULL, name TEXT NOT NULL,
                crc INTEGER, size INTEGER, sha256 TEXT, phash TEXT, dhash TEXT,
                width INTEGER, height INTEGER, taken TEXT, thumb BLOB, error TEXT,
                marked INTEGER NOT NULL DEFAULT 0, UNIQUE(zip, name))""")
        cols = {r[1] for r in self.con.execute("PRAGMA table_info(photos)")}
        if "reviewed" not in cols:  # catálogos criados por versões anteriores
            self.con.execute("ALTER TABLE photos ADD COLUMN reviewed INTEGER NOT NULL DEFAULT 0")
        self.con.commit()

    def close(self):
        with self.lock:
            self.con.close()

    def known(self) -> dict:
        with self.lock:
            rows = self.con.execute("SELECT zip, name, crc, size FROM photos").fetchall()
        return {(z, n): (c, s) for z, n, c, s in rows}

    def remove_missing(self, present: set):
        with self.lock:
            rows = self.con.execute("SELECT id, zip, name FROM photos").fetchall()
            gone = [(i,) for i, z, n in rows if (z, n) not in present]
            self.con.executemany("DELETE FROM photos WHERE id=?", gone)
            self.con.commit()

    def save(self, zip_name: str, recs: list[dict]):
        with self.lock:
            self.con.executemany(
                """INSERT INTO photos(zip, name, crc, size, sha256, phash, dhash, width,
                       height, taken, thumb, error, marked)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0)
                   ON CONFLICT(zip, name) DO UPDATE SET crc=excluded.crc,
                       size=excluded.size, sha256=excluded.sha256, phash=excluded.phash,
                       dhash=excluded.dhash, width=excluded.width, height=excluded.height,
                       taken=excluded.taken, thumb=excluded.thumb, error=excluded.error,
                       marked=0, reviewed=0""",
                [(zip_name, r["name"], r["crc"], r["size"], r.get("sha256"), r.get("phash"),
                  r.get("dhash"), r.get("width"), r.get("height"), r.get("taken"),
                  r.get("thumb"), r.get("error")) for r in recs])
            self.con.commit()

    def photos(self) -> list[Photo]:
        with self.lock:
            rows = self.con.execute(
                """SELECT id, zip, name, size, sha256, phash, dhash, width, height, taken,
                          marked, reviewed FROM photos WHERE error IS NULL AND sha256 IS NOT NULL
                   ORDER BY zip, name""").fetchall()
        return [Photo(i, z, n, s, sha, int(ph, 16), int(dh, 16), w, h, t, bool(m), bool(r))
                for i, z, n, s, sha, ph, dh, w, h, t, m, r in rows]

    def thumb(self, photo_id: int) -> bytes | None:
        with self.lock:
            row = self.con.execute("SELECT thumb FROM photos WHERE id=?", (photo_id,)).fetchone()
        return row[0] if row else None

    def set_marked(self, ids, value: bool):
        with self.lock:
            self.con.executemany("UPDATE photos SET marked=? WHERE id=?",
                                 [(int(value), i) for i in ids])
            self.con.commit()

    def set_reviewed(self, ids, value: bool = True):
        with self.lock:
            self.con.executemany("UPDATE photos SET reviewed=? WHERE id=?",
                                 [(int(value), i) for i in ids])
            self.con.commit()

    def clear_marks(self):
        with self.lock:
            self.con.execute("UPDATE photos SET marked=0")
            self.con.commit()

    def counts(self) -> dict:
        with self.lock:
            total, errors, marked, marked_bytes = self.con.execute(
                """SELECT COUNT(*), SUM(error IS NOT NULL), SUM(marked),
                          SUM(CASE WHEN marked THEN size ELSE 0 END) FROM photos""").fetchone()
        return {"total": total or 0, "errors": errors or 0, "marked": marked or 0,
                "marked_bytes": marked_bytes or 0}

    def marked_by_zip(self) -> dict[str, list[tuple[int, str, int, str]]]:
        with self.lock:
            rows = self.con.execute(
                "SELECT id, zip, name, size, sha256 FROM photos WHERE marked=1 ORDER BY zip, name"
            ).fetchall()
        out: dict[str, list] = {}
        for i, z, n, s, sha in rows:
            out.setdefault(z, []).append((i, n, s, sha))
        return out

    def delete_ids(self, ids):
        with self.lock:
            self.con.executemany("DELETE FROM photos WHERE id=?", [(i,) for i in ids])
            self.con.commit()


# ---------------------------------------------------------------------------
# Análise
# ---------------------------------------------------------------------------

def default_workers() -> int:
    return max(1, min((os.cpu_count() or 2) - 1, 8))


def scan(catalog: Catalog, progress=None, stop: threading.Event | None = None,
         workers: int | None = None) -> dict:
    """Analisa as fotos ainda não catalogadas. progress(etapa, feitos, total, msg)."""
    progress = progress or (lambda *a: None)
    folder = catalog.folder
    zips = list_zips(folder)
    if not zips:
        raise RuntimeError("Nenhum arquivo .zip encontrado nesta pasta.")

    present, todo, bad_zips = set(), {}, []
    known = catalog.known()
    for k, z in enumerate(zips):
        progress("indice", k, len(zips), f"Lendo o índice de {z}…")
        try:
            with zipfile.ZipFile(os.path.join(folder, z)) as zf:
                for info in zf.infolist():
                    if not is_photo(info):
                        continue
                    key = (z, info.filename)
                    present.add(key)
                    if known.get(key) != (info.CRC, info.file_size):
                        todo.setdefault(z, []).append((info.filename, info.CRC, info.file_size))
        except (zipfile.BadZipFile, OSError) as e:
            bad_zips.append(f"{z}: {e}")
    catalog.remove_missing(present)

    total = len(present)
    n_todo = sum(len(v) for v in todo.values())
    done = total - n_todo
    progress("fotos", done, total, f"{done} de {total} fotos já analisadas")
    batches = [(os.path.join(folder, z), items[i:i + BATCH_SIZE])
               for z, items in todo.items() for i in range(0, len(items), BATCH_SIZE)]
    stopped = False
    if batches:
        with ProcessPoolExecutor(max_workers=workers or default_workers(),
                                 mp_context=multiprocessing.get_context("spawn")) as ex:
            futures = [ex.submit(_process_batch, p, it) for p, it in batches]
            for fut in as_completed(futures):
                if stop is not None and stop.is_set():
                    stopped = True
                    ex.shutdown(wait=True, cancel_futures=True)
                    break
                z, recs = fut.result()
                catalog.save(z, recs)
                done += len(recs)
                progress("fotos", done, total, f"Analisando fotos: {done} de {total} ({z})")
    return {"total": total, "analyzed_now": n_todo, "stopped": stopped, "bad_zips": bad_zips}


# ---------------------------------------------------------------------------
# Agrupamento
# ---------------------------------------------------------------------------

if hasattr(np, "bitwise_count"):
    _popcount = np.bitwise_count
else:  # numpy < 2.0
    _LUT = np.array([bin(i).count("1") for i in range(256)], dtype=np.uint8)

    def _popcount(x):
        x = np.ascontiguousarray(x)
        return _LUT[x.view(np.uint8)].reshape(*x.shape, 8).sum(-1)


def _quality_key(p: Photo):
    return (-(p.width or 0) * (p.height or 0), -(p.size or 0), p.zip, p.name)


def build_groups(catalog: Catalog, threshold: int = DEFAULT_THRESHOLD, progress=None) -> list[Group]:
    """Agrupa fotos idênticas (mesmo SHA-256) e, se threshold >= 0, parecidas."""
    progress = progress or (lambda *a: None)
    photos = catalog.photos()
    n = len(photos)
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    rep_of_sha: dict[str, int] = {}
    for i, p in enumerate(photos):
        if p.sha256 in rep_of_sha:
            union(rep_of_sha[p.sha256], i)
        else:
            rep_of_sha[p.sha256] = i

    if threshold >= 0 and len(rep_of_sha) > 1:
        reps = np.array(list(rep_of_sha.values()))
        P = np.array([photos[i].phash for i in reps], dtype=np.uint64)
        D = np.array([photos[i].dhash for i in reps], dtype=np.uint64)
        m = len(reps)
        cols = np.arange(m)
        step = 512
        for s in range(0, m, step):
            e = min(m, s + step)
            progress("agrupar", s, m, "Comparando fotos…")
            close = _popcount(P[s:e, None] ^ P[None, :]) <= threshold
            close &= cols[None, :] > np.arange(s, e)[:, None]
            ii, jj = np.nonzero(close)
            if len(ii):
                ii += s
                keep = _popcount(D[ii] ^ D[jj]) <= threshold
                for a, b in zip(reps[ii[keep]], reps[jj[keep]]):
                    union(int(a), int(b))

    clusters: dict[int, list[Photo]] = {}
    for i, p in enumerate(photos):
        clusters.setdefault(find(i), []).append(p)
    groups = []
    for members in clusters.values():
        if len(members) < 2:
            continue
        members.sort(key=_quality_key)
        groups.append(Group(members, exact=len({p.sha256 for p in members}) == 1))
    groups.sort(key=lambda g: (min((p.taken or "9999") for p in g.photos), g.photos[0].name))
    progress("agrupar", 1, 1, f"{len(groups)} grupos encontrados")
    return groups


def mark_exact_copies(catalog: Catalog) -> int:
    """Marca todas as cópias idênticas, deixando exatamente uma de cada sem marcar."""
    by_sha: dict[str, list[Photo]] = {}
    for p in catalog.photos():
        by_sha.setdefault(p.sha256, []).append(p)
    to_mark, to_keep = [], []
    for copies in by_sha.values():
        if len(copies) < 2:
            continue
        copies.sort(key=lambda p: (p.marked, p.zip, p.name))  # mantém uma, de preferência já desmarcada
        to_keep.append(copies[0].id)
        to_mark.extend(p.id for p in copies[1:])
    catalog.set_marked(to_mark, True)
    catalog.set_marked(to_keep, False)
    return len(to_mark)


# ---------------------------------------------------------------------------
# Exclusão (reescreve os zips sem as fotos marcadas)
# ---------------------------------------------------------------------------

def _rewrite_zip(src: str, dst: str, remove: set[str], progress=None) -> tuple[list, int]:
    """Copia src para dst sem os arquivos em `remove`. Devolve (entradas mantidas, removidos)."""
    kept, removed = [], 0
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", allowZip64=True) as zout:
        zout.comment = zin.comment
        infos = zin.infolist()
        for k, info in enumerate(infos):
            if info.filename in remove:
                removed += 1
                continue
            ni = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            ni.compress_type = info.compress_type
            ni.external_attr = info.external_attr
            ni.create_system = info.create_system
            ni.comment = info.comment
            if info.is_dir():
                zout.writestr(ni, b"")
            else:
                ni.file_size = info.file_size  # dica para usar ZIP64 em arquivos > 2 GB
                with zin.open(info) as s, zout.open(ni, "w") as d:
                    shutil.copyfileobj(s, d, 1024 * 1024)
                if ni.CRC != info.CRC:
                    raise RuntimeError(f"Falha de verificação ao copiar {info.filename}")
            kept.append(info)
            if progress and k % 20 == 0:
                progress(k, len(infos))
    return kept, removed


def _verify_zip(path: str, expected: list[zipfile.ZipInfo]):
    with zipfile.ZipFile(path) as zf:
        got = {(i.filename, i.CRC, i.file_size) for i in zf.infolist()}
        want = {(i.filename, i.CRC, i.file_size) for i in expected}
        if got != want or len(zf.infolist()) != len(expected):
            raise RuntimeError(f"O zip novo {os.path.basename(path)} não confere com o esperado.")


def apply_deletions(catalog: Catalog, mode: str, out_folder: str | None = None,
                    progress=None) -> dict:
    """mode='copy': grava zips novos em out_folder (originais intactos).
    mode='replace': substitui cada zip original, um de cada vez.
    progress(etapa, feitos, total, msg)."""
    progress = progress or (lambda *a: None)
    folder = catalog.folder
    if mode == "copy":
        if not out_folder or os.path.abspath(out_folder) == os.path.abspath(folder):
            raise ValueError("Escolha uma pasta de destino diferente da pasta dos zips.")
        os.makedirs(out_folder, exist_ok=True)
    marked = catalog.marked_by_zip()
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join(out_folder if mode == "copy" else folder, f"_fotos_apagadas_{stamp}.csv")
    total_removed = total_bytes = 0
    with open(log_path, "w", newline="", encoding="utf-8-sig") as logf:
        log = csv.writer(logf, delimiter=";")
        log.writerow(["zip", "arquivo", "tamanho_bytes", "sha256"])
        for zi, (z, entries) in enumerate(marked.items(), 1):
            src = os.path.join(folder, z)
            dst = os.path.join(out_folder, z) if mode == "copy" else src
            tmp = dst + ".parcial"
            need = os.path.getsize(src) - sum(e[2] for e in entries) + 50 * 1024 * 1024
            free = shutil.disk_usage(os.path.dirname(tmp)).free
            if free < need:
                raise RuntimeError(
                    f"Espaço livre insuficiente para reescrever {z}: precisa de cerca de "
                    f"{need / 2**30:.1f} GB e há {free / 2**30:.1f} GB livres.")
            label = f"[{zi}/{len(marked)}] Reescrevendo {z}"
            progress("apagar", 0, 1, label)
            try:
                kept, removed = _rewrite_zip(
                    src, tmp, {e[1] for e in entries},
                    lambda k, n: progress("apagar", k, n, f"{label} ({k}/{n} arquivos)"))
                _verify_zip(tmp, kept)
                os.replace(tmp, dst)
            except BaseException:
                if os.path.exists(tmp):
                    os.remove(tmp)
                raise
            for _i, name, size, sha in entries:
                log.writerow([z, name, size, sha])
            logf.flush()
            if mode == "replace":
                catalog.delete_ids([e[0] for e in entries])
            total_removed += removed
            total_bytes += sum(e[2] for e in entries)
    return {"removed": total_removed, "bytes": total_bytes, "zips": len(marked), "log": log_path}
