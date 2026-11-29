from datetime import datetime
from pathlib import Path
import json
import re
import threading

_HISTORY_LOCK = threading.Lock()
_AGENDA_LOCK = threading.Lock()

EMOCOES_VALIDAS = ("neutra", "charmosa", "manhosa", "determinada")

MARCADORES_SECAO_1 = [
    "=== SECAO 1: IDENTIDADE DA SAYURI (NÚCLEO PERMANENTE) ===",
    "=== SECAO 1: IDENTIDADE DA SAYURI (NUCLEO PERMANENTE) ===",
    "=== SECAO 1: PERSONALIDADE, APARÊNCIA E VOZ DA SAYURI ===",
    "=== SECAO 1: PERSONALIDADE, APARENCIA E VOZ DA SAYURI ===",
]

MARCADORES_SECAO_2 = [
    "=== SECAO 2: SOBRE O JUSCELINO (CONTEXTO ATUALIZÁVEL) ===",
    "=== SECAO 2: SOBRE O JUSCELINO (CONTEXTO ATUALIZAVEL) ===",
    "=== SECAO 2: SOBRE MIM, PLANOS E FATOS IMPORTANTES ===",
]

SECAO_3 = "=== SECAO 3: REGISTRO DAS CONVERSAS ==="


def _encontrar_marcador(texto: str, marcadores: list[str]) -> str | None:
    for marcador in marcadores:
        if marcador in texto:
            return marcador
    return None


def extrair_secoes(caminho: Path) -> tuple[str, str, str]:
    if not caminho.exists():
        return "", "", ""

    texto = caminho.read_text(encoding="utf-8", errors="replace")
    secao1_texto = ""
    secao2_texto = ""
    secao3_texto = ""

    m1 = _encontrar_marcador(texto, MARCADORES_SECAO_1)
    m2 = _encontrar_marcador(texto, MARCADORES_SECAO_2)

    if m1 and m2 and texto.find(m1) < texto.find(m2):
        _, resto = texto.split(m1, 1)
        secao1_texto, resto2 = resto.split(m2, 1)
        if SECAO_3 in resto2:
            secao2_texto, secao3_texto = resto2.split(SECAO_3, 1)
        else:
            secao2_texto = resto2
    elif m1 and SECAO_3 in texto and texto.find(m1) < texto.find(SECAO_3):
        _, resto = texto.split(m1, 1)
        secao1_texto, secao3_texto = resto.split(SECAO_3, 1)
    elif m2 and SECAO_3 in texto and texto.find(m2) < texto.find(SECAO_3):
        _, resto = texto.split(m2, 1)
        secao2_texto, secao3_texto = resto.split(SECAO_3, 1)
    elif SECAO_3 in texto:
        secao2_texto, secao3_texto = texto.split(SECAO_3, 1)
    else:
        secao2_texto = texto

    return secao1_texto.strip(), secao2_texto.strip(), secao3_texto.strip()


def load_identity_sections(identity_path: Path, max_chars: int | None = 16000) -> str:
    if not identity_path.exists():
        return ""
    s1, s2, _ = extrair_secoes(identity_path)
    combinado = "\n\n".join(p for p in (s1, s2) if p).strip()
    if not combinado:
        combinado = identity_path.read_text(encoding="utf-8", errors="replace").strip()
    if max_chars is None or max_chars <= 0:
        return combinado
    return combinado[:max_chars]


def load_recent_history_tail(history_path: Path, max_chars: int = 3500) -> str:
    if not history_path.exists():
        return ""
    _, _, s3 = extrair_secoes(history_path)
    content = (s3 or history_path.read_text(encoding="utf-8", errors="replace")).strip()
    if len(content) <= max_chars:
        return content
    return content[-max_chars:]


def calcular_contexto_temporal(history_tail: str, agora: datetime | None = None) -> tuple[str, str]:
    agora_dt = agora or datetime.now()
    linhas_ts = re.findall(r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]", history_tail)
    matches_emo = re.findall(r"Sayuri\s*\(([^)]+)\)", history_tail)
    emocao_ant = matches_emo[-1].strip().lower() if matches_emo else "neutra"
    if emocao_ant not in EMOCOES_VALIDAS:
        emocao_ant = "neutra"

    if not linhas_ts:
        return "primeira interacao registrada", emocao_ant

    try:
        ultimo = datetime.strptime(linhas_ts[-1], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return "tempo indeterminado", emocao_ant

    segs = max(0, int((agora_dt - ultimo).total_seconds()))
    if segs < 60:
        tempo_str = f"{segs} segundo(s) atras"
    elif segs < 3600:
        tempo_str = f"{segs // 60} minuto(s) atras"
    elif segs < 86400:
        tempo_str = f"{segs // 3600} hora(s) e {(segs % 3600) // 60} min atras"
    else:
        tempo_str = f"{segs // 86400} dia(s) atras"
    return tempo_str, emocao_ant


def inferir_emocao_turno(
    texto_usuario: str,
    resposta_sayuri: str,
    fallback: str = "neutra",
    emocao_anterior: str | None = None,
) -> str:
    base_emo = (
        emocao_anterior.strip().lower()
        if isinstance(emocao_anterior, str) and emocao_anterior.strip().lower() in EMOCOES_VALIDAS
        else (fallback.strip().lower() if isinstance(fallback, str) and fallback.strip().lower() in EMOCOES_VALIDAS else "neutra")
    )
    user_low = (texto_usuario or "").lower()
    resp_low = (resposta_sayuri or "").lower()
    combined = f"{user_low} {resp_low}"

    scores = {emo: 0.0 for emo in EMOCOES_VALIDAS}

    # Sinais graduais por intenção/tom (evita disparar apenas por palavras técnicas soltas)
    if any(k in user_low for k in ("travou", "urgente", "decisão", "decisao", "resolver", "foco", "meta", "prioridade", "executar")):
        scores["determinada"] += 1.2
    if any(k in resp_low for k in ("vamos direto", "foco", "resolver", "passo a passo", "objetivo", "firm")):
        scores["determinada"] += 0.7

    if any(k in user_low for k in ("cansad", "sono", "preguiça", "preguica", "manha", "manhosa", "dengo", "saudade", "carinho")):
        scores["manhosa"] += 1.2
    if any(k in resp_low for k in ("dengo", "manh", "soninho", "colinho", "calma")):
        scores["manhosa"] += 0.7

    if any(k in user_low for k in ("gracinha", "provoc", "charme", "charmosa", "elogio", "bonita", "linda", "sorriso", "brincando")):
        scores["charmosa"] += 1.2
    if any(k in resp_low for k in ("sorriso", "provoc", "charme", "gracinha")):
        scores["charmosa"] += 0.7

    # Inércia suave para manter continuidade natural entre turnos
    scores[base_emo] += 0.85

    best_emo = max(scores.items(), key=lambda item: item[1])
    if best_emo[1] < 1.2:
        return base_emo
    return best_emo[0]


def append_history_turn(
    history_path: Path,
    user_text: str,
    assistant_text: str,
    emocao: str = "neutra",
    monologo_interno: str = "",
    max_chars: int = 120000,
) -> None:
    clean_user = (user_text or "").strip()
    clean_assistant = (assistant_text or "").strip()
    if not clean_user and not clean_assistant:
        return

    emo = emocao.strip().lower() if emocao else "neutra"
    if emo not in EMOCOES_VALIDAS:
        emo = "neutra"

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = (
        f"[{stamp}] Você: {clean_user}\n"
        f"[{stamp}] Sayuri ({emo}): {clean_assistant}\n"
        f"{'-' * 50}\n"
    )

    with _HISTORY_LOCK:
        history_path.parent.mkdir(parents=True, exist_ok=True)
        existing = ""
        if history_path.exists():
            existing = history_path.read_text(encoding="utf-8", errors="replace")

        if SECAO_3 in existing:
            prefix, tail = existing.split(SECAO_3, 1)
            novo_tail = (tail.rstrip() + "\n" + entry)
            if len(novo_tail) > max_chars:
                novo_tail = novo_tail[-max_chars:]
            updated = prefix.rstrip() + f"\n\n{SECAO_3}\n\n" + novo_tail.lstrip()
        else:
            base = existing.rstrip()
            if base and not base.endswith("\n"):
                base += "\n"
            updated = (base + f"\n{SECAO_3}\n\n" + entry) if base else (f"{SECAO_3}\n\n" + entry)
            if len(updated) > max_chars:
                updated = updated[-max_chars:]

        tmp_path = history_path.with_suffix(f"{history_path.suffix}.tmp")
        tmp_path.write_text(updated, encoding="utf-8")
        tmp_path.replace(history_path)

        if (monologo_interno or "").strip():
            log_mono = history_path.parent / "monologo_sayuri.log"
            with log_mono.open("a", encoding="utf-8") as lm:
                lm.write(f"[{stamp}] ({emo}) {monologo_interno.strip()}\n")


def carregar_agenda(caminho: Path) -> list[dict]:
    if not caminho.exists():
        return []
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        return dados if isinstance(dados, list) else []
    except Exception:
        return []


def salvar_agenda(itens: list[dict], caminho: Path) -> None:
    with _AGENDA_LOCK:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps(itens, ensure_ascii=False, indent=2), encoding="utf-8")


def formatar_resumo_agenda(caminho: Path) -> str:
    pendentes = [it for it in carregar_agenda(caminho) if not it.get("concluido", False)]
    if not pendentes:
        return "Nenhum compromisso pendente."
    return "; ".join(
        f"[#{it.get('id')} {it.get('texto')} - {it.get('data_hora', 'sem horario')}]"
        for it in pendentes
    )


def _parsear_data_hora(texto_restante: str) -> tuple[str, str]:
    partes = texto_restante.strip().split()
    if (
        len(partes) >= 2
        and len(partes[0]) == 10
        and partes[0].count("-") == 2
        and len(partes[1]) == 5
        and ":" in partes[1]
    ):
        return f"{partes[0]} {partes[1]}", " ".join(partes[2:]).strip()
    if partes and len(partes[0]) == 5 and ":" in partes[0]:
        return f"{datetime.now().strftime('%Y-%m-%d')} {partes[0]}", " ".join(partes[1:]).strip()
    return "sem horario", texto_restante.strip()


def processar_comando_agenda(texto: str, caminho: Path) -> tuple[bool, str]:
    raw = (texto or "").strip()
    if not raw.lower().startswith("/agenda:"):
        return False, ""
    corpo = raw[len("/agenda:"):].strip()
    itens = carregar_agenda(caminho)

    if not corpo or corpo.lower() in ("listar", "list", "ver"):
        if not itens:
            return True, "Agenda vazia. Use: /agenda: add [data hora] compromisso"
        out = [
            f"#{it.get('id')} [{'OK' if it.get('concluido') else 'PENDENTE'}] {it.get('texto')} ({it.get('data_hora', 'sem horario')})"
            for it in itens
        ]
        return True, f"Agenda ({caminho.name}): " + " | ".join(out)

    partes = corpo.split(None, 1)
    acao = partes[0].lower()
    resto = partes[1].strip() if len(partes) > 1 else ""

    if acao in ("add", "adicionar", "novo", "nova"):
        if not resto:
            return True, "Informe o compromisso: /agenda: add compromisso"
        dh, desc = _parsear_data_hora(resto)
        novo_id = max([int(x.get("id", 0) or 0) for x in itens], default=0) + 1
        itens.append({
            "id": novo_id,
            "texto": desc or resto,
            "data_hora": dh,
            "concluido": False,
            "criado_em": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        salvar_agenda(itens, caminho)
        return True, f"Compromisso #{novo_id} salvo em {caminho.name} ({dh}): {desc or resto}"

    if acao in ("concluir", "feito", "ok", "done"):
        try:
            alvo_id = int(resto.strip())
        except ValueError:
            return True, "Uso: /agenda: concluir ID"
        for it in itens:
            if int(it.get("id", 0) or 0) == alvo_id:
                it["concluido"] = True
                salvar_agenda(itens, caminho)
                return True, f"Compromisso #{alvo_id} marcado como concluido."
        return True, f"Compromisso #{alvo_id} nao encontrado."

    if acao in ("remover", "rm", "del", "excluir"):
        try:
            alvo_id = int(resto.strip())
        except ValueError:
            return True, "Uso: /agenda: remover ID"
        novos = [it for it in itens if int(it.get("id", 0) or 0) != alvo_id]
        if len(novos) == len(itens):
            return True, f"Compromisso #{alvo_id} nao encontrado."
        salvar_agenda(novos, caminho)
        return True, f"Compromisso #{alvo_id} removido."

    dh, desc = _parsear_data_hora(corpo)
    novo_id = max([int(x.get("id", 0) or 0) for x in itens], default=0) + 1
    itens.append({
        "id": novo_id,
        "texto": desc or corpo,
        "data_hora": dh,
        "concluido": False,
        "criado_em": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    salvar_agenda(itens, caminho)
    return True, f"Compromisso #{novo_id} salvo em {caminho.name} ({dh}): {desc or corpo}"
