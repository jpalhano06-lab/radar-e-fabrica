"""O vigia do ffmpeg (util.rodar): processo que para de gravar morre, em vez de segurar a fila por horas."""
import sys

import pytest

from fabrica import shorts, util


class _Projeto:
    config, perfil = {}, {}


def test_processo_parado_morre(tmp_path):
    saida = tmp_path / "parado.mp4"
    saida.write_bytes(b"x")
    comando = [sys.executable, "-c", "import time; time.sleep(60)"]
    with pytest.raises(RuntimeError, match="travado"):
        util._rodar_vigiado(comando, saida, parado_s=0.5)


def test_processo_que_grava_termina(tmp_path):
    saida = tmp_path / "anda.mp4"
    codigo = (f"import time\nf=open({str(saida)!r},'wb')\n"
              "for _ in range(8):\n f.write(b'x'*10); f.flush(); time.sleep(0.15)\nprint('ok')")
    r = util._rodar_vigiado([sys.executable, "-c", codigo], saida, parado_s=0.6)
    assert r.returncode == 0 and r.stdout.strip() == "ok"


def test_saida_que_nao_da_para_vigiar():
    assert util._saida_do_ffmpeg(["ffmpeg", "-i", "a.wav", "-f", "null", "-"]) is None
    assert util._saida_do_ffmpeg(["ffmpeg", "-i", "a.mp4", "q/img_%04d.png"]) is None
    assert util._saida_do_ffmpeg(["ffmpeg", "-i", "a.mp4", r"C:\x\final.mp4"]).name == "final.mp4"


def test_shorts_desligados_por_padrao():
    assert shorts.config(_Projeto())["ativo"] is False
