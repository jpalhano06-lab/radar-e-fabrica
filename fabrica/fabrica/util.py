"""Funções pequenas usadas em várias etapas."""
import json
import subprocess
import sys
import threading
import time


def gravar_cache(arquivo, dados, indent=2) -> None:
    """Grava o JSON do cache inteiro ou nada: escreve num arquivo temporário e troca, para uma queda no meio não deixar
    meio arquivo. O temporário leva o número da thread, porque lotes diferentes gravam ao mesmo tempo."""
    temporario = arquivo.with_name(f"{arquivo.name}.{threading.get_ident()}.tmp")
    temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=indent), encoding="utf-8")
    for tentativa in range(8):
        try:
            temporario.replace(arquivo)
            return
        except PermissionError:
            # no Windows a troca falha enquanto outra thread troca ou lê o mesmo arquivo: tenta de novo em instantes
            if tentativa == 7:
                temporario.unlink(missing_ok=True)
                raise
            time.sleep(0.02 * (tentativa + 1))


def ler_cache(arquivo):
    """O JSON do cache, ou None quando não existe ou está corrompido (aí a etapa roda de novo, em vez de parar)."""
    try:
        return json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ffmpeg que passa este tempo sem gravar um byte no arquivo de saída está travado e morre (ver rodar)
FFMPEG_PARADO_S = 15 * 60


def _saida_do_ffmpeg(comando: list):
    """O arquivo que o ffmpeg grava (o último argumento), ou None quando não dá para acompanhar: saída para '-' ou
    NUL, ou sequência de imagens (img_%04d.png)."""
    from pathlib import Path
    ultimo = comando[-1]
    if ultimo.startswith("-") or ultimo.upper() in ("NUL", "/DEV/NULL") or "%" in ultimo or ":" in ultimo[2:]:
        return None
    return Path(ultimo)


def rodar(comando: list, parado_s: float = None) -> subprocess.CompletedProcess:
    """Roda o comando e levanta RuntimeError se ele falhar. Nunca herda a entrada do servidor (stdin=DEVNULL).

    ffmpeg ganha -nostdin e um vigia: se o arquivo de saída passar `parado_s` segundos (padrão FFMPEG_PARADO_S) sem
    mudar de tamanho, o ffmpeg está travado, morre e o erro sobe. Em 2026-11-26 um short do roteiro-32 ficou 3 horas
    parado com 0 % de CPU e o arquivo pela metade, e a fila inteira esperou por ele."""
    comando = [str(c) for c in comando]
    nome = comando[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    saida = None
    if nome in ("ffmpeg", "ffmpeg.exe"):
        if "-nostdin" not in comando:
            comando.insert(1, "-nostdin")
        saida = _saida_do_ffmpeg(comando)
    if saida is None:
        resultado = subprocess.run(comando, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    else:
        resultado = _rodar_vigiado(comando, saida, FFMPEG_PARADO_S if parado_s is None else parado_s)
    if resultado.returncode != 0:
        raise RuntimeError(f"Falhou {' '.join(comando[:4])} ...\n{resultado.stderr[-2000:]}")
    return resultado


def _rodar_vigiado(comando: list, saida, parado_s: float) -> subprocess.CompletedProcess:
    import tempfile
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(comando, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        ultimo, desde = None, time.monotonic()
        while True:
            try:
                proc.wait(timeout=min(5.0, max(parado_s / 4, 0.05)))
                break
            except subprocess.TimeoutExpired:
                pass
            try:
                tamanho = saida.stat().st_size
            except OSError:
                tamanho = None
            if tamanho != ultimo:
                ultimo, desde = tamanho, time.monotonic()
            elif time.monotonic() - desde > parado_s:
                proc.kill()
                proc.wait()
                raise RuntimeError(f"ffmpeg travado: {saida.name} ficou {parado_s / 60:.0f} min sem crescer "
                                   f"({ultimo or 0} bytes); o processo foi encerrado")
        out.seek(0)
        err.seek(0)
        ler = lambda f: f.read().decode("utf-8", errors="replace")
        return subprocess.CompletedProcess(comando, proc.returncode, ler(out), ler(err))


def duracao_audio(caminho) -> float:
    r = rodar(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", caminho])
    return float(json.loads(r.stdout)["format"]["duration"])


def mmss(segundos: float) -> str:
    m, s = divmod(int(round(segundos)), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def confirmar(pergunta: str, sim: bool = False) -> bool:
    if sim:
        return True
    if not sys.stdin.isatty():
        raise SystemExit(f"{pergunta}\nSem terminal para responder. Rode de novo com --sim para aprovar o gasto.")
    return input(f"{pergunta} [s/N] ").strip().lower() in ("s", "sim")


# ---------------------------------------------------------------- gravação de arquivo à prova de Windows

import threading as _threading

_TRAVAS_DE_ARQUIVO: dict = {}
_TRAVA_DAS_TRAVAS = _threading.Lock()


def _trava_do_arquivo(caminho) -> "_threading.Lock":
    chave = str(caminho).lower()
    with _TRAVA_DAS_TRAVAS:
        return _TRAVAS_DE_ARQUIVO.setdefault(chave, _threading.Lock())


def gravar_atomico(destino, texto: str, tentativas: int = 40, espera: float = 0.25) -> None:
    """Grava o texto num temporário e troca pelo destino, sem deixar arquivo pela metade.

    No Windows a troca falha com "Acesso negado" (WinError 5) se, naquele instante, outra parte estiver lendo o
    destino (o editor lê o cenas.json e o criacao.json o tempo todo): ela é tentada de novo por até 10 s. Cada gravação
    tem o próprio temporário (antes era sempre NOME.tmp, e duas gravações ao mesmo tempo se atropelavam) e as gravações
    do mesmo arquivo neste processo vão uma de cada vez. Caso real: no 12-animais-estranhos (2026-10-12) a cena
    animada 434 a 436 se perdeu com "Acesso negado: cenas.json.tmp"."""
    import os
    import time
    from pathlib import Path

    destino = Path(destino)
    with _trava_do_arquivo(destino):
        temporario = destino.with_name(f"{destino.name}.{os.getpid()}.{_threading.get_ident()}.tmp")
        # fsync antes de trocar: sem ele uma queda de energia troca o arquivo por um de zeros (2026-11-04, 23:24)
        with open(temporario, "w", encoding="utf-8") as saida:
            saida.write(texto)
            saida.flush()
            os.fsync(saida.fileno())
        for tentativa in range(tentativas):
            try:
                temporario.replace(destino)
                return
            except PermissionError:
                if tentativa == tentativas - 1:
                    temporario.unlink(missing_ok=True)
                    raise
                time.sleep(espera)
