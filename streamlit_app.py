import streamlit as st
import pandas as pd
import zipfile
import io
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Set, Tuple, Dict
import matplotlib.pyplot as plt
from collections import Counter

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

THRESHOLD_COMPARTILHAMENTO = 85  # % para "🚨 Provável"
EVIDENCIAS_TOP = 12              # n-gramas raros por par
EVIDENCIAS_MAX_CHARS = 140
SNIPPET_CAP_PER_PROJECT = 8000

# =========================
# CSS: força TODOS botões vermelhos e uploader destacado
# =========================
RED_CSS = """
<style>
:root {
  --vermelho:#c62828; --vermelho-hover:#b71c1c;
  --branco:#ffffff; --azul-escuro:#0B2A59;
  --azul-claro:#E7EEF7; --texto:#0b2a59; --borda:#dbe3ef;
}

/* Base e textos */
.stApp { background: var(--branco); }
h1,h2,h3,h4,h5,h6 { color: var(--azul-escuro) !important; }

/* Sidebar */
[data-testid="stSidebar"] { background: var(--azul-escuro) !important; }
[data-testid="stSidebar"] * { color: var(--branco) !important; }

/* TODOS os botões vermelhos (cobre diferentes versões do Streamlit) */
.stButton > button,
.stDownloadButton > button,
button[kind],                    /* kind="primary"/"secondary" */
[data-testid="baseButton-secondary"] > div > button,
[data-testid="baseButton-primary"] > div > button,
[data-testid="stBaseButton-button"],
button[role="button"],
button {
  background: var(--vermelho) !important;
  color: var(--branco) !important;
  border-radius: 8px !important;
  border: none !important;
  font-weight: 600 !important;
}
.stButton > button:hover,
.stDownloadButton > button:hover,
button[kind]:hover,
[data-testid="baseButton-secondary"] > div > button:hover,
[data-testid="baseButton-primary"] > div > button:hover,
[data-testid="stBaseButton-button"]:hover,
button[role="button"]:hover,
button:hover {
  background: var(--vermelho-hover) !important;
}

/* File uploader: borda e hover */
[data-testid="stFileUploaderDropzone"] {
  border: 2px dashed var(--vermelho) !important;
  background: #fff7f7 !important;
}
[data-testid="stFileUploaderDropzone"]:hover {
  background: #ffefef !important;
}

/* Chips de arquivos */
.chip {
  display:inline-flex; align-items:center;
  padding:4px 10px; margin:4px 6px 0 0;
  border-radius:999px; background: var(--azul-claro); color: var(--texto);
  font-size:12px; border:1px solid var(--borda); white-space:nowrap;
}
</style>
"""

# =========================
# Tokenização e shingles
# =========================
_token_re = re.compile(r"[A-Za-z_]\w+|\d+|[^\sA-Za-z0-9_]", re.UNICODE)

def _read_zip_files(file_like) -> List[Tuple[str, bytes]]:
    files = []
    with zipfile.ZipFile(file_like, "r") as z:
        names = z.namelist()[:MAX_FILES_PER_ZIP]
        for name in names:
            if not name.lower().endswith(EXTENSOES): continue
            try:
                info = z.getinfo(name)
                if info.file_size > MAX_FILE_BYTES: continue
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
    window = tokens[:k]
    h = hash(tuple(window))
    sh.add(h)
    if len(sn) < SNIPPET_CAP_PER_PROJECT:
        sn[h] = " ".join(window)[:EVIDENCIAS_MAX_CHARS]
    for i in range(k, len(tokens)):
        window = (*window[1:], tokens[i])
        h = hash(tuple(window))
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
    if not a and not b: return 100.0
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
# Confiança (aluno pode ter “dado um tapa”)
# =========================
def confidence_score(sim_pct: float, shared_hashes: Set[int], dfreq: Dict[int, int], n_projects: int,
                     size_a: int, size_b: int) -> float:
    # raridade média dos n-gramas compartilhados (IDF-like normalizado 0..1)
    if shared_hashes:
        idfs = []
        for h in shared_hashes:
            df = max(1, dfreq.get(h, 1))
            idf = max(0.0, (1.0 - (df - 1) / max(1, n_projects - 1)))
            idfs.append(idf)
        rarity = sum(idfs) / len(idfs)
    else:
        rarity = 0.0
    # proximidade do tamanho do projeto
    if size_a + size_b > 0:
        size_ratio = 1.0 - abs(size_a - size_b) / max(size_a, size_b, 1)
    else:
        size_ratio = 0.0
    score = 0.60 * (sim_pct / 100.0) + 0.25 * rarity + 0.15 * size_ratio
    return round(100.0 * score, 2)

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
        if s is None: continue
        for h in s:
            c[h] += 1
    return dict(c)

def pair_evidence_report(name_a: str, name_b: str,
                         shared: List[Tuple[int, str, str]],
                         sim_pct: float, conf_pct: float) -> bytes:
    lines = [
        "Comparação de Projetos (ZIP vs ZIP)",
        f"Aluno 1: {name_a}",
        f"Aluno 2: {name_b}",
        f"Similaridade do Projeto: {sim_pct:.2f}%",
        f"Confidence Score: {conf_pct:.2f}%",
        "-" * 72
    ]
    for i, (_, sa, sb) in enumerate(shared, 1):
        lines.append(f"[{i}] Trecho idêntico (n-grama):")
        lines.append(f"  A: {sa}")
        lines.append(f"  B: {sb}")
        lines.append("")
    return "\n".join(lines).encode("utf-8")

def compare_all(names: List[str], sigs: List[Set[int]], indexes: List[Dict[int, str]], sizes: List[int],
                progress_cb, log_cb) -> Tuple[pd.DataFrame, Dict[Tuple[int,int], Dict]]:
    results = []
    evidences: Dict[Tuple[int,int], Dict] = {}
    n = len(names)
    total = n * (n - 1) // 2
    if total == 0:
        return pd.DataFrame(columns=["Aluno 1", "Aluno 2", "Similaridade do Projeto (%)", "Confiança (%)", "Indício de Compartilhamento"]), evidences

    dfreq = docfreq_across_projects(sigs)
    start = time.time()
    done = 0

    for i in range(n):
        for j in range(i + 1, n):
            if not should_continue():
                log_cb(f"⏹️ Comparação interrompida. Pares concluídos: {done}/{total}.")
                df = pd.DataFrame(results)
                if not df.empty:
                    df["Similaridade do Projeto (%)"] = df["Similaridade do Projeto (%)"].map(lambda x: f"{x:.2f}%")
                    df["Confiança (%)"] = df["Confiança (%)"].map(lambda x: f"{x:.2f}%")
                return df, evidences

            shared_hashes = (sigs[i] or set()) & (sigs[j] or set())
            sim = jaccard(sigs[i] or set(), sigs[j] or set())

            # Evidências top por raridade
            if shared_hashes:
                ordered = sorted(
                    shared_hashes, key=lambda h: (dfreq.get(h, 1), (indexes[i].get(h,"") + indexes[j].get(h,"")))
                )[:EVIDENCIAS_TOP]
                shared_samples = [(h, indexes[i].get(h, ""), indexes[j].get(h, "")) for h in ordered]
            else:
                shared_samples = []

            conf = confidence_score(sim, set(shared_hashes), dfreq, n, sizes[i], sizes[j])

            results.append({
                "Aluno 1": names[i],
                "Aluno 2": names[j],
                "Similaridade do Projeto (%)": sim,
                "Confiança (%)": conf,
                "Indício de Compartilhamento": "🚨 Provável" if conf >= THRESHOLD_COMPARTILHAMENTO else "✅ Sem indício",
            })

            evidences[(i, j)] = { "sim": sim, "conf": conf, "shared": shared_samples }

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

    # CSS deve ser injetado IMEDIATAMENTE após set_page_config
    st.markdown(RED_CSS, unsafe_allow_html=True)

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

    # Chips com nomes
    names = [os.path.splitext(f.name)[0] for f in uploaded_files]
    st.markdown("**Arquivos recebidos:**")
    st.markdown("".join([f'<span class="chip">{n}</span>' for n in names]), unsafe_allow_html=True)

    # Feedback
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

        if st.session_state.last_vals:
            st.subheader("Distribuição das similaridades de projeto")
            fig, ax = plt.subplots()
            ax.hist(st.session_state.last_vals, bins=10, edgecolor="black")
            ax.set_xlabel("Similaridade do Projeto (%)")
            ax.set_ylabel("Frequência de pares")
            ax.set_title("Histograma de similaridade entre projetos (ZIP vs ZIP)")
            st.pyplot(fig)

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
            if df is not None and not df.empty:
                vals = df["Similaridade do Projeto (%)"].str.replace("%", "", regex=False).astype(float).tolist()
            else:
                vals = []
            st.session_state.last_vals = vals
            st.session_state.pair_evidence = evid_map

            # Exibição
            if df is not None and not df.empty:
                st.subheader("Comparação entre projetos (nível ZIP)")
                st.dataframe(df, use_container_width=True)

                # Suspeitos com maior confiança
                try:
                    top = df[df["Indício de Compartilhamento"].str.contains("Provável")].copy()
                    if not top.empty:
                        top["score"] = top["Confiança (%)"].str.replace("%","", regex=False).astype(float)
                        top = top.sort_values("score", ascending=False).drop(columns=["score"])
                        st.subheader("Pares com maior confiança de compartilhamento")
                        st.dataframe(top, use_container_width=True)
                except Exception:
                    pass

                if vals:
                    st.subheader("Distribuição das similaridades de projeto")
                    fig, ax = plt.subplots()
                    ax.hist(vals, bins=10, edgecolor="black")
                    ax.set_xlabel("Similaridade do Projeto (%)"); ax.set_ylabel("Frequência de pares")
                    ax.set_title("Histograma de similaridade entre projetos (ZIP vs ZIP)")
                    st.pyplot(fig)

                # Evidências por par (expanders com download)
                st.subheader("Evidências (amostras de trechos idênticos por par)")
                for (i, j), ev in (st.session_state.pair_evidence or {}).items():
                    sim = ev["sim"]; conf = ev["conf"]; samples = ev["shared"]
                    with st.expander(f"{names[i]}  ×  {names[j]}  |  Similaridade: {sim:.2f}%  |  Confiança: {conf:.2f}%"):
                        if not samples:
                            st.write("Sem amostras exibíveis (trechos compartilhados muito genéricos ou inexistentes).")
                        else:
                            for k, (_, sa, sb) in enumerate(samples, 1):
                                st.markdown(f"**{k}.**")
                                st.code(f"A: {sa}", language="text")
                                st.code(f"B: {sb}", language="text")
                        report_bytes = pair_evidence_report(names[i], names[j], samples, sim, conf)
                        st.download_button(
                            f"Baixar evidências ({names[i]}_vs_{names[j]}.txt)",
                            data=report_bytes,
                            file_name=f"evidencias_{names[i]}_vs_{names[j]}.txt",
                            mime="text/plain",
                        )

                # Excel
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
