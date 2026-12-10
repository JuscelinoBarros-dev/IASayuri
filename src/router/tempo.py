from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

try:
    import holidays
    _HAS_HOLIDAYS = True
except ImportError:
    _HAS_HOLIDAYS = False


def _periodo_do_dia(hora: int) -> str:
    if 0 <= hora < 6:
        return "madrugada"
    if 6 <= hora < 12:
        return "manhã"
    if 12 <= hora < 18:
        return "tarde"
    return "noite"


def obter_contexto_temporal(
    tz_name: str = "America/Sao_Paulo",
    subdiv: str = "RN",
) -> str:
    """Retorna contexto temporal local (Brasil) com data, hora, período, dia útil/fds e feriados."""
    agora = datetime.now(ZoneInfo(tz_name))
    amanha = agora + timedelta(days=1)

    dias_semana = [
        "segunda-feira",
        "terça-feira",
        "quarta-feira",
        "quinta-feira",
        "sexta-feira",
        "sábado",
        "domingo",
    ]
    dia_semana = dias_semana[agora.weekday()]
    periodo = _periodo_do_dia(agora.hour)
    tipo_dia = "fim de semana" if agora.weekday() >= 5 else "dia útil"

    info_feriado = "indisponível"
    if _HAS_HOLIDAYS:
        anos = {agora.year, amanha.year}
        br_holidays = holidays.country_holidays("BR", subdiv=subdiv, years=anos)

        hoje_d = agora.date()
        amanha_d = amanha.date()

        if hoje_d in br_holidays:
            info_feriado = f"HOJE é feriado ({br_holidays.get(hoje_d)})"
        elif amanha_d in br_holidays:
            info_feriado = f"não (amanhã é feriado: {br_holidays.get(amanha_d)})"
        else:
            info_feriado = "não"

    return (
        f"[Contexto temporal agora: {agora.strftime('%d/%m/%Y')}, {dia_semana}, "
        f"{agora.strftime('%H:%M')} ({agora.strftime('%z')}) | "
        f"período: {periodo} | {tipo_dia} | feriado BR: {info_feriado}]"
    )


if __name__ == "__main__":
    print(obter_contexto_temporal())
