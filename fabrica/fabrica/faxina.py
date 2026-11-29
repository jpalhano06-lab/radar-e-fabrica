"""Faxina de disco: das produções prontas há mais de faxina.dias, só fica o vídeo.

Pedido do usuário em 2026-11-26: "a gente mantém só o vídeo MP4 e descarta o resto, render e tudo". Com 11 vídeos por
dia e uns 5 GB cada na primeira semana (render, imagens, animações, mídia, trilha, narração), a faxina antiga, que só
tirava as sobras do render depois de 7 dias, nunca alcançava: o disco de 931 GB chegou a 4,6 GB livres.

Depois de faxina.dias (2) do final.mp4, o projeto fica com:
- final.mp4 e final_vertical.mp4;
- os arquivos pequenos da raiz (.json, .txt, .srt, .md, .jpg...), que somam uns 2 MB por vídeo e mantêm o projeto na
  lista, o kit de publicação, a thumbnail e as legendas para subir o vídeo;
- render/linha.json (a abertura, que o Radar usa para medir o tempo).
Todo o resto sai para sempre: render/, imagens/, midia/, animacoes/, trilha/, narracao/, narracao.wav... Corrigir uma
cena depois disso não dá mais: o vídeo teria de ser feito de novo.

Roda depois de cada entrega, sempre (faxina.livre_gb, se posto, faz ela só entrar com o disco abaixo dessa folga). Só
toca em projeto com final.mp4, parado há uma hora e fora da lixeira (_*).
"""
import json
import shutil
import sys
import time
from pathlib import Path

DIAS = 2          # produção mais nova que isso continua inteira, para corrigir uma cena depressa
LIVRE_GB = None   # None: limpa sempre. Um número: só limpa com o disco abaixo dessa folga
FICAM = {"final.mp4", "final_vertical.mp4"}
PEQUENO = 20 * 2**20  # arquivo da raiz abaixo disso fica (json, legendas, thumbnail); acima, sai
FICAM_NO_RENDER = {"linha.json"}
PARADO_HA = 3600  # segundos sem gravar nada no projeto para ele contar como parado


def _config() -> dict:
    from .config import config_geral

    return config_geral().get("faxina") or {}


def _tamanho(caminho: Path) -> int:
    if caminho.is_file():
        return caminho.stat().st_size
    return sum(f.stat().st_size for f in caminho.rglob("*") if f.is_file())


def _sobras(projeto: Path) -> list:
    """Tudo do projeto que sai: as pastas (menos render/linha.json) e os arquivos grandes da raiz, menos o vídeo."""
    sobras = []
    for item in projeto.iterdir():
        if item.is_dir():
            if item.name == "render":
                sobras += [r for r in item.iterdir() if r.name not in FICAM_NO_RENDER]
            else:
                sobras.append(item)
        elif item.name not in FICAM and (item.suffix.lower() in (".mp4", ".wav", ".mov", ".mp3")
                                         or item.stat().st_size > PEQUENO):
            sobras.append(item)
    return sobras


def _pode_limpar(projeto: Path, agora: float, dias: float) -> bool:
    final = projeto / "final.mp4"
    if not final.is_file() or agora - final.stat().st_mtime < dias * 86400:
        return False
    if (projeto / "render_andamento.json").exists():
        return False  # render rodando ou para retomar: ele precisa das cenas
    for nome in ("cenas.json", "criacao.json", "chamadas.jsonl"):
        arquivo = projeto / nome
        if arquivo.exists() and agora - arquivo.stat().st_mtime < PARADO_HA:
            return False
    try:
        return json.loads((projeto / "criacao.json").read_text(encoding="utf-8")).get("status") != "processando"
    except (OSError, ValueError):
        return True  # projeto de antes do criacao.json, ou arquivo quebrado: o final.mp4 antigo já diz que acabou


def candidatos(raiz: Path, dias: float = DIAS, agora: float | None = None) -> list:
    """Os projetos que podem ser limpos, do mais antigo para o mais novo."""
    agora = time.time() if agora is None else agora
    pastas = [p for p in raiz.iterdir() if p.is_dir() and not p.name.startswith("_") and _sobras(p)
              and _pode_limpar(p, agora, dias)]
    return sorted(pastas, key=lambda p: (p / "final.mp4").stat().st_mtime)


def limpar_projeto(projeto: Path) -> int:
    """Apaga as sobras do render deste projeto. Devolve os bytes liberados."""
    liberado = 0
    for sobra in _sobras(projeto):
        tamanho = _tamanho(sobra)
        try:
            shutil.rmtree(sobra) if sobra.is_dir() else sobra.unlink()
            liberado += tamanho
        except OSError:
            continue  # arquivo aberto em outro programa: fica para a próxima
    return liberado


def faxinar(log=print, raiz: Path | None = None, cfg: dict | None = None, simular: bool = False) -> int:
    """Libera espaço até a folga de faxina.livre_gb. Devolve os bytes liberados (ou os que liberaria, em simular)."""
    from .projeto import PROJETOS

    cfg = _config() if cfg is None else cfg
    if cfg.get("ativo", True) is False:
        return 0
    raiz = Path(raiz or PROJETOS)
    folga = cfg.get("livre_gb", LIVRE_GB)
    alvo = float("inf") if folga is None else float(folga) * 2**30
    livre = shutil.disk_usage(raiz).free
    if livre >= alvo:
        return 0
    liberado, limpos = 0, 0
    for projeto in candidatos(raiz, float(cfg.get("dias", DIAS))):
        if livre + liberado >= alvo:
            break
        liberado += sum(_tamanho(s) for s in _sobras(projeto)) if simular else limpar_projeto(projeto)
        limpos += 1
    if limpos:
        verbo = "liberaria" if simular else "liberou"
        log(f"  faxina: {verbo} {liberado / 2**30:.1f} GB em {limpos} produção(ões) antiga(s); "
            f"nelas fica só o vídeo")
    return liberado


if __name__ == "__main__":
    faxinar(simular="--apagar" not in sys.argv)
