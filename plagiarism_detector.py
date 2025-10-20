import streamlit as st
try:
    from fpdf import FPDF
except Exception:
    # Fallback usando reportlab se fpdf não estiver disponível
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas
        import io as _io

        class FPDF:
            def __init__(self):
                self._buf = _io.BytesIO()
                self._c = canvas.Canvas(self._buf, pagesize=letter)
                self._x = 40
                self._y = 750
                self._page_no = 0  # controla se já iniciamos a 1ª página

            def add_page(self):
                # 1ª chamada só inicia; da 2ª em diante quebra página
                if self._page_no > 0:
                    self._c.showPage()
                self._page_no += 1
                self._y = 750

            def set_font(self, *args, **kwargs):
                return  # noop

            def cell(self, w, h, txt="", ln=0, border=0, align=''):
                self._c.drawString(self._x, self._y, str(txt))
                self._y -= h

            def ln(self, h=10):
                self._y -= h

            def multi_cell(self, w, h, txt):
                for line in str(txt).splitlines():
                    self.cell(w, h, line)

            def output(self, dest='S'):
                self._c.save()
                data = self._buf.getvalue()
                if dest == 'S':
                    return data.decode('latin-1', errors='ignore')
                return data
    except Exception:
        raise ImportError("fpdf não instalado e fallback com reportlab falhou. Instale 'fpdf' ou 'reportlab'.")

import pandas as pd
import zipfile
import io
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Set, Tuple, Dict
from collections import Counter
import hashlib

# =========================
# Configurações
# =========================
EXTENSOES = (
    ".js", ".ts", ".tsx", ".jsx", ".vue",
    ".py", ".java", ".kt", ".go", ".rs",
    ".cpp", ".c", ".html", ".css"
)
SHINGLE_SIZE = 5                 # 3..7 recomendado
MAX_FILE_BYTES = 1_000_000       # 1MB por arquivo
MAX_FILES_PER_ZIP = 2000
MAX_WORKERS = min(8, os.cpu_count() or 4)

THRESHOLD_COMPARTILHAMENTO = 85  # % para “🚨 Provável”
EVIDENCIAS_TOP = 12              # n-gramas raros por par
EVIDENCIAS_MAX_CHARS = 140
SNIPPET_CAP_PER_PROJECT = 8000

# =========================
# CSS
# =========================
GREEN_CSS = """
<style>
:root { --verde:#2e7d32; --verde-hover:#1b5e20; --branco:#ffffff; --azul-escuro:#0B2A59;
        --azul-claro:#E7EEF7; --texto:#0b2a59; --borda:#dbe3ef; }
.stApp { background: var(--branco); }
h1,h2,h3,h4,h5,h6 { color: var(--azul-escuro) !important; }
[data-testid="stSidebar"] { background: var(--azul-escuro) !important; }
[data-testid="stSidebar"] * { color: var(--branco) !important; }
.stButton > button, .stDownloadButton > button, button[kind],
[data-testid="baseButton-secondary"] > div > button,
[data-testid="baseButton-primary"] > div > button,
[data-testid="stBaseButton-button"], button[role="button"], button {
  background: var(--verde) !important; color: var(--branco) !important; border-radius: 8px !important;
  border: none !important; font-weight: 600 !important;
}
.stButton > button:hover, .stDownloadButton > button:hover, button[kind]:hover,
[data-testid="baseButton-secondary"] > div > button:hover,
[data-testid="baseButton-primary"] > div > button:hover,
[data-testid="stBaseButton-button"]:hover, button[role="button"]:hover, button:hover {
  background: var(--verde-hover) !important;
}
[data-testid="stFileUploaderDropzone"] { border: 2px dashed var(--verde) !important; background: #f6fff6 !important; }
[data-testid="stFileUploaderDropzone"]:hover { background: #ecffec !important; }
.chip { display:inline-flex; align-items:center; padding:4px 10px; margin:4px 6px 0 0; border-radius:999px;
        background: var(--azul-claro); color: var(--texto); font-size:12px; border:1px solid var(--borda); white-space:nowrap; }
</style>
"""

# =========================
# Tokenização e shingles (hash estável)
# =========================
_token_re = re.compile(r"[A-Za-z_]\w+|\d+|[^\sA-Za-z0-9_]", re.UNICODE)

def _stable_hash(tokens_tuple: tuple) -> int:
    h = hashlib.blake2b(repr(tokens_tuple).encode('utf-8'), digest_size=8).hexdigest()
    return int(h, 16)

def _read_zip_files(file_like) -> List[Tuple[str, bytes]]:
    files = []
    with zipfile.ZipFile(file_like, "r") as z:
        names = z.namelist()[:MAX_FILES_PER_ZIP]
        for name in names:
            if not name.lower().endswith(EXTENSOES):
                continue
            try:
                info = z.getinfo(name)
                if info.file_size > MAX_FILE_BYTES:
                    continue
                with z.open(name) as f:
                    data = f.read()
                if b"\x00" in data[:4096]:  # binário
                    continue
                files.append((name, data))
            except Exception:
                pass
    return files

def _tokens_from_bytes(b: bytes) -> List[str]:
    text = b.decode("utf-8", errors="ignore")
    return [t.lower() for t in _token_re.findall(text)]

def _shingles_and_snippets(tokens: List[str], k: int) -> Tuple[Set[int], Dict[int, str]]:
    sh: Set[int] = set()
    sn: Dict[int, str] = {}
    if len(tokens) < k:
        return sh, sn
    window = tuple(tokens[:k])
    h = _stable_hash(window)
    sh.add(h)
    if len(sn) < SNIPPET_CAP_PER_PROJECT:
        sn[h] = " ".join(window)[:EVIDENCIAS_MAX_CHARS]
    for i in range(k, len(tokens)):
        window = (*window[1:], tokens[i])
        h = _stable_hash(window)
        if h not in sh:
            sh.add(h)
            if h not in sn and len(sn) < SNIPPET_CAP_PER_PROJECT:
                sn[h] = " ".join(window)[:EVIDENCIAS_MAX_CHARS]
    return sh, sn

def project_signature_and_index(file_like) -> Tuple[Set[int], Dict[int, str], int]:
    sig: Set[int] = set()
    idx: Dict[int, str] = {}
    total = 0
    for _, data in _read_zip_files(file_like):
        tokens = _tokens_from_bytes(data)
        s, sn = _shingles_and_snippets(tokens, SHINGLE_SIZE)
        sig |= s
        total += len(s)
        for h, sample in sn.items():
            if h not in idx:
                idx[h] = sample
    return sig, idx, total

def jaccard(a: Set[int], b: Set[int]) -> float:
    if not a and not b:
        return 100.0
    inter = len(a & b); uni = len(a | b)
    return 100.0 * inter / max(uni, 1)

# =========================
# Cache
# =========================
@st.cache_data(show_spinner=False)
def cached_project_sig_and_index(file_bytes: bytes):
    return project_signature_and_index(io.BytesIO(file_bytes))

# =========================
# Estados e controles
# =========================
def ensure_session_keys():
    defaults = dict(running=False, stop=False, last_df=None, last_vals=None, pair_evidence=None)
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

def on_start():
    st.session_state.stop = False
    st.session_state.running = True
    st.session_state.pair_evidence = None

def on_stop():
    st.session_state.stop = True

def on_clear():
    st.session_state.update(dict(running=False, stop=False, last_df=None, last_vals=None, pair_evidence=None))
    st.rerun()

def on_force_clear_cache():
    st.cache_data.clear()
    st.session_state.update(dict(running=False, stop=False, last_df=None, last_vals=None, pair_evidence=None))
    st.rerun()

def should_continue():
    return not st.session_state.stop

# =========================
# Confiança
# =========================
def confidence_score(sim_pct: float, shared_hashes: Set[int], dfreq: Dict[int, int], n_projects: int,
                     size_a: int, size_b: int) -> float:
    # raridade média (IDF-like)
    if shared_hashes:
        idfs = []
        for h in shared_hashes:
            df = max(1, dfreq.get(h, 1))
            idf = max(0.0, (1.0 - (df - 1) / max(1, n_projects - 1)))
            idfs.append(idf)
        rarity = sum(idfs) / len(idfs)
    else:
        rarity = 0.0
    # proximidade do tamanho
    if size_a + size_b > 0:
        size_ratio = 1.0 - abs(size_a - size_b) / max(size_a, size_b, 1)
    else:
        size_ratio = 0.0
    score = 0.60 * (sim_pct / 100.0) + 0.25 * rarity + 0.15 * size_ratio
    return round(100.0 * score, 2)

# =========================
# Helpers PDF seguro
# =========================
def _safe_multicell(pdf, text: str, line_h: float = 5.0, max_run: int = 80):
    # largura útil
    try:
        usable_w = pdf.w - pdf.l_margin - pdf.r_margin
    except Exception:
        usable_w = 180
    # normaliza e injeta quebras
    safe = text.encode("latin-1", errors="replace").decode("latin-1")
    safe = re.sub(rf"(\S{{{max_run}}})", r"\1 ", safe)
    try:
        pdf.set_x(pdf.l_margin)
    except Exception:
        pass
    pdf.multi_cell(usable_w, line_h, safe)

# =========================
# Relatórios (TXT/PDF)
# =========================
def pair_evidence_report_txt(name_a: str, name_b: str,
                             shared: List[Tuple[int, str, str]],
                             sim_pct: float, conf_pct: float,
                             nshared: int) -> bytes:
    lines = [
        "Comparação de Projetos (ZIP vs ZIP)",
        f"Aluno 1: {name_a}",
        f"Aluno 2: {name_b}",
        f"Similaridade do Projeto: {sim_pct:.2f}%",
        f"Confidence Score: {conf_pct:.2f}%",
        f"N-gramas compartilhados: {nshared}",
        "-" * 72
    ]
    for i, (_, sa, sb) in enumerate(shared, 1):
        lines.append(f"[{i}] Trecho idêntico (n-grama):")
        lines.append(f"  A: {sa}")
        lines.append(f"  B: {sb}")
        lines.append("")
    return "\n".join(lines).encode("utf-8")

def pair_evidence_report_pdf(name_a: str, name_b: str,
                             shared: List[Tuple[int, str, str]],
                             sim_pct: float, conf_pct: float,
                             nshared: int) -> bytes:
    pdf = FPDF()
    try:
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.set_left_margin(15)
        pdf.set_right_margin(15)
    except Exception:
        pass
    pdf.add_page()

    try: pdf.set_font("Helvetica", "B", 16)
    except Exception: pdf.set_font("Arial", "B", 16)

    try: usable_w = pdf.w - pdf.l_margin - pdf.r_margin
    except Exception: usable_w = 180

    pdf.cell(usable_w, 10, "Relatório de Evidências de Plágio", 0, 1, "C")
    pdf.ln(6)

    try: pdf.set_font("Helvetica", "", 12)
    except Exception: pdf.set_font("Arial", "", 12)

    _safe_multicell(pdf, f"Aluno 1: {name_a}", line_h=6)
    _safe_multicell(pdf, f"Aluno 2: {name_b}", line_h=6)
    _safe_multicell(pdf, f"Similaridade do Projeto: {sim_pct:.2f}%", line_h=6)
    _safe_multicell(pdf, f"Confidence Score: {conf_pct:.2f}%", line_h=6)
    _safe_multicell(pdf, f"N-gramas compartilhados: {nshared}", line_h=6)
    pdf.ln(4)

    try: pdf.set_font("Helvetica", "B", 12)
    except Exception: pdf.set_font("Arial", "B", 12)
    _safe_multicell(pdf, "Trechos Idênticos (N-gramas):", line_h=6)

    try: pdf.set_font("Helvetica", "", 10)
    except Exception: pdf.set_font("Arial", "", 10)

    for i, (_, sa, sb) in enumerate(shared, 1):
        _safe_multicell(pdf, f"\n[{i}] Trecho idêntico:", line_h=5)
        _safe_multicell(pdf, f"  A: {sa}", line_h=5)
        _safe_multicell(pdf, f"  B: {sb}", line_h=5)
        pdf.ln(1)

    out = pdf.output(dest='S')
    return out.encode('latin-1', errors='ignore') if isinstance(out, str) else bytes(out)

# =========================
# Pipeline
# =========================
def process_signatures(uploaded_files, progress_cb, log_cb):
    start = time.time()
    tasks = {}
    sigs = [None] * len(uploaded_files)
    indexes = [None] * len(uploaded_files)
    sizes = [0] * len(uploaded_files)

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        for idx, f in enumerate(uploaded_files):
            b = f.getvalue()
            fut = ex.submit(cached_project_sig_and_index, b)
            tasks[fut] = idx

        done_cnt = 0
        for fut in as_completed(tasks):
            if not should_continue():
                log_cb("⏹️ Leitura interrompida pelo usuário.")
                break
            idx = tasks[fut]
            try:
                sig, ix, sz = fut.result()
                sigs[idx], indexes[idx], sizes[idx] = sig, ix, sz
            except Exception:
                sigs[idx], indexes[idx], sizes[idx] = set(), {}, 0
            done_cnt += 1
            elapsed = time.time() - start
            avg = elapsed / max(done_cnt, 1)
            eta = int((len(uploaded_files) - done_cnt) * avg)
            progress_cb(done_cnt / len(uploaded_files), f"Lendo e indexando {done_cnt}/{len(uploaded_files)} | ETA ~ {eta}s")
    return sigs, indexes, sizes

def docfreq_across_projects(sigs: List[Set[int]]) -> Dict[int, int]:
    c = Counter()
    for s in sigs:
        if s is None: 
            continue
        for h in s:
            c[h] += 1
    return dict(c)

def _select_shared_samples(shared_hashes: Set[int], dfreq: Dict[int, int],
                           idx_a: Dict[int, str], idx_b: Dict[int, str]) -> List[Tuple[int, str, str]]:
    """
    Seleciona até EVIDENCIAS_TOP n-gramas compartilhados priorizando raridade.
    Se não houver nenhum snippet 'raro', faz fallback pegando os primeiros disponíveis.
    """
    if not shared_hashes:
        return []
    # Ordena por (df, tamanho médio do snippet) => mais raros e mais curtos primeiro
    ordered = sorted(shared_hashes, key=lambda h: (dfreq.get(h, 1), len((idx_a.get(h, "") + idx_b.get(h, "")))))[:EVIDENCIAS_TOP]
    samples = [(h, idx_a.get(h, "")[:EVIDENCIAS_MAX_CHARS], idx_b.get(h, "")[:EVIDENCIAS_MAX_CHARS]) for h in ordered]
    # Fallback: se todos vierem vazios, pega qualquer um que tenha snippet em A ou B
    if not any(sa or sb for _, sa, sb in samples):
        for h in list(shared_hashes)[:EVIDENCIAS_TOP]:
            sa = idx_a.get(h, "")[:EVIDENCIAS_MAX_CHARS]
            sb = idx_b.get(h, "")[:EVIDENCIAS_MAX_CHARS]
            if sa or sb:
                samples.append((h, sa, sb))
    # Filtra vazios absolutos
    samples = [(h, sa, sb) for h, sa, sb in samples if (sa or sb)]
    return samples

def compare_all(names: List[str], sigs: List[Set[int]], indexes: List[Dict[int, str]], sizes: List[int],
                progress_cb, log_cb) -> Tuple[pd.DataFrame, Dict[Tuple[int,int], Dict]]:
    results = []
    evidences: Dict[Tuple[int,int], Dict] = {}
    n = len(names)
    total = n * (n - 1) // 2
    if total == 0:
        return pd.DataFrame(columns=["Aluno 1", "Aluno 2", "Similaridade do Projeto (%)", "Confiança (%)",
                                     "Indício de Compartilhamento", "N-gramas compartilhados"]), evidences

    dfreq = docfreq_across_projects(sigs)
    start = time.time(); done = 0

    for i in range(n):
        for j in range(i + 1, n):
            if not should_continue():
                log_cb(f"⏹️ Comparação interrompida. Pares concluídos: {done}/{total}.")
                df = pd.DataFrame(results)
                if not df.empty:
                    df["Similaridade do Projeto (%)"] = df["Similaridade do Projeto (%)"].map(lambda x: f"{x:.2f}%")
                    df["Confiança (%)"] = df["Confiança (%)"].map(lambda x: f"{x:.2f}%")
                return df, evidences

            a_sig = sigs[i] or set(); b_sig = sigs[j] or set()
            shared_hashes = a_sig & b_sig
            sim = jaccard(a_sig, b_sig)
            nshared = len(shared_hashes)

            # Evidências top por raridade + fallback
            shared_samples = _select_shared_samples(shared_hashes, dfreq, indexes[i] or {}, indexes[j] or {})

            conf = confidence_score(sim, set(shared_hashes), dfreq, n, sizes[i], sizes[j])

            results.append({
                "Aluno 1": names[i],
                "Aluno 2": names[j],
                "Similaridade do Projeto (%)": sim,
                "Confiança (%)": conf,
                "Indício de Compartilhamento": "🚨 Provável" if conf >= THRESHOLD_COMPARTILHAMENTO else "✅ Sem indício",
                "N-gramas compartilhados": nshared
            })

            evidences[(i, j)] = { "sim": sim, "conf": conf, "shared": shared_samples, "nshared": nshared }

            done += 1
            elapsed = time.time() - start
            avg = elapsed / max(done, 1)
            eta = int((total - done) * avg)
            progress_cb(done / total, f"Comparando pares {done}/{total} | ETA ~ {eta}s")
            if done % max(1, total // 10) == 0:
                log_cb(f"{done}/{total} pares processados…")

    df = pd.DataFrame(results)
    df["Similaridade do Projeto (%)"] = df["Similaridade do Projeto (%)"].map(lambda x: f"{x:.2f}%")
    df["Confiança (%)"] = df["Confiança (%)"].map(lambda x: f"{x:.2f}%")
    log_cb(f"✅ Concluído em ~{int(time.time() - start)}s. {total} pares comparados.")
    return df, evidences

# =========================
# Interface
# =========================
def interface():
    st.set_page_config(page_title="Detector de Cópias de Projetos", page_icon="📁", layout="wide")
    st.markdown(GREEN_CSS, unsafe_allow_html=True)
    ensure_session_keys()

    st.title("Detector de Cópias de Projetos – Similaridade por PROJETO (ZIP)")
    st.write("Envie **.zip** dos projetos, clique **Iniciar** e acompanhe o **progresso com ETA**. Você pode **Interromper** a qualquer momento. Evidências mostram **trechos idênticos** (n-gramas).")

    with st.sidebar:
        st.subheader("Upload dos projetos")
        uploaded_files = st.file_uploader(
            "Selecione um ou mais arquivos ZIP",
            type=["zip"], accept_multiple_files=True,
            help="Cada ZIP deve conter o projeto completo do aluno."
        )
        c1, c2, c3 = st.columns(3)
        with c1:
            st.button("▶️ Iniciar", on_click=on_start,
                      disabled=st.session_state.running or not uploaded_files,
                      help="Inicia a leitura/comparação.")
        with c2:
            st.button("⏹️ Interromper", on_click=on_stop,
                      disabled=not st.session_state.running,
                      help="Para o processamento (mostra resultados parciais).")
        with c3:
            st.button("🧹 Limpar", on_click=on_clear, help="Limpa resultados e estado.")

        st.divider()
        st.button("🔁 Forçar limpar cache + recarregar CSS", on_click=on_force_clear_cache,
                  help="Use se as cores não atualizarem.")

    if not uploaded_files:
        st.info("Envie os arquivos ZIP na barra lateral para habilitar **Iniciar**.")
        return

    # Chips
    names = [os.path.splitext(f.name)[0] for f in uploaded_files]
    st.markdown("**Arquivos recebidos:**")
    st.markdown("".join([f'<span class="chip">{n}</span>' for n in names]), unsafe_allow_html=True)

    # Progresso & logs
    st.subheader("Progresso e logs")
    p_read = st.progress(0.0, text="Aguardando início…")
    p_comp = st.progress(0.0, text="")
    log_box = st.empty()

    def log(msg: str): log_box.info(msg)
    def upd_read(p, text): p_read.progress(min(max(p, 0.0), 1.0), text=text)
    def upd_comp(p, text): p_comp.progress(min(max(p, 0.0), 1.0), text=text)

    # Mostrar último resultado se não estiver rodando
    if not st.session_state.running and st.session_state.last_df is not None:
        st.success("Mostrando último resultado calculado.")
        df = st.session_state.last_df.copy()
        st.subheader("Comparação entre projetos (nível ZIP)")
        st.dataframe(df, use_container_width=True)

        if not df.empty:
            buff = io.BytesIO()
            with pd.ExcelWriter(buff, engine="xlsxwriter") as w:
                df.to_excel(w, index=False, sheet_name="Relatorio_Projetos")
            st.download_button(
                "Baixar relatório em Excel",
                data=buff.getvalue(),
                file_name="relatorio_copia.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

    # Execução
    if st.session_state.running:
        st.info("🛠️ App trabalhando… você pode clicar **Interromper** a qualquer momento.")
        # 1) Assinaturas + índices de evidência
        sigs, indexes, sizes = process_signatures(uploaded_files, upd_read, log)
        if not should_continue():
            st.session_state.running = False

        # 2) Comparações + evidências
        if st.session_state.running and should_continue():
            df, evid_map = compare_all(names, sigs, indexes, sizes, upd_comp, log)
            st.session_state.running = False

            # Guarda resultados
            st.session_state.last_df = df
            vals = df["Similaridade do Projeto (%)"].str.replace("%", "", regex=False).astype(float).tolist() if (df is not None and not df.empty) else []
            st.session_state.last_vals = vals
            st.session_state.pair_evidence = evid_map

            # Exibição — Tabela geral
            if df is not None and not df.empty:
                st.subheader("Comparação entre projetos (nível ZIP)")
                st.dataframe(df, use_container_width=True)

                # Evidências APENAS para suspeitos (🚨 Provável)
                st.subheader("Evidências para pares suspeitos (🚨 Provável)")
                suspeitos = df[df["Indício de Compartilhamento"].str.contains("Provável", na=False)]
                if suspeitos.empty:
                    st.info("Nenhum par suspeito encontrado com o limiar atual.")
                else:
                    name_to_idx = {n: i for i, n in enumerate(names)}
                    for _, row in suspeitos.iterrows():
                        a = row["Aluno 1"]; b = row["Aluno 2"]
                        i, j = name_to_idx[a], name_to_idx[b]
                        ev = st.session_state.pair_evidence.get((i, j)) or st.session_state.pair_evidence.get((j, i))
                        if not ev:
                            continue
                        sim = ev["sim"]; conf = ev["conf"]; samples = ev["shared"]; nshared = ev.get("nshared", 0)

                        with st.expander(f"{a}  ×  {b}  |  Similaridade: {sim:.2f}%  |  Confiança: {conf:.2f}%  |  N-gramas: {nshared}"):
                            # Métricas rápidas
                            col1, col2, col3 = st.columns(3)
                            col1.metric("Similaridade (%)", f"{sim:.2f}")
                            col2.metric("Confiança (%)", f"{conf:.2f}")
                            col3.metric("N-gramas compartilhados", nshared)

                            if not samples:
                                st.warning("Sem snippets exibíveis — porém há interseção de n-gramas. Verifique manualmente os zips.")
                            else:
                                # Tabela de evidências
                                evid_df = pd.DataFrame(
                                    [{"#": k, "Trecho A": sa, "Trecho B": sb}
                                     for k, (_, sa, sb) in enumerate(samples, 1)]
                                )
                                st.dataframe(evid_df, use_container_width=True, hide_index=True)

                                # Código bruto (útil para copiar)
                                for k, (_, sa, sb) in enumerate(samples, 1):
                                    st.markdown(f"**{k}.**")
                                    st.code(f"A: {sa}", language="text")
                                    st.code(f"B: {sb}", language="text")

                            # Downloads
                            report_txt_bytes = pair_evidence_report_txt(a, b, samples, sim, conf, nshared)
                            st.download_button(
                                f"Baixar evidências ({a}_vs_{b}.txt)",
                                data=report_txt_bytes,
                                file_name=f"evidencias_{a}_vs_{b}.txt",
                                mime="text/plain",
                                key=f"download_txt_{a}_{b}"
                            )
                            report_pdf_bytes = pair_evidence_report_pdf(a, b, samples, sim, conf, nshared)
                            st.download_button(
                                f"Baixar evidências ({a}_vs_{b}.pdf)",
                                data=report_pdf_bytes,
                                file_name=f"evidencias_{a}_vs_{b}.pdf",
                                mime="application/pdf",
                                key=f"download_pdf_{a}_{b}"
                            )

                # Excel geral
                buff = io.BytesIO()
                with pd.ExcelWriter(buff, engine="xlsxwriter") as w:
                    df.to_excel(w, index=False, sheet_name="Relatorio_Projetos")
                st.download_button(
                    "Baixar relatório em Excel",
                    data=buff.getvalue(),
                    file_name="relatorio_copia.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            else:
                st.warning("Nenhum resultado para exibir (talvez interrompido antes da comparação).")

if __name__ == "__main__":
    interface()
