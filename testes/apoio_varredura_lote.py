"""Mesa parada num PONTO do envio de um lote pela fila de extração, para ser morta (critério 2 do lançamento;
test_varredura_lote). Não é módulo de teste.

Uso: apoio_varredura_lote.py servidor RAIZ --ponto PONTO --marca MARCA [--extracao local|processos]. Sobe a Mesa como
``apoio_trava_processo.py servidor`` (provedor simulado, dados sintéticos, mesmo caminho de ``main``) e, quando o envio
chega ao ponto, grava MARCA ({"ponto": ..., e o pid do processo de extração no ponto ``processo``}) e espera ali até o
teste matar o processo (TerminateProcess no Windows, SIGKILL no Linux).

Pontos:
  recebido      os arquivos recebidos na pasta de preparo da fila, antes de virarem lote (nada enfileirado)
  enfileirado   o lote gravado na fila, antes de o coordenador começar
  extraindo     dentro da extração do primeiro arquivo (modo local: thread da Mesa)
  extraido      o resultado do primeiro arquivo gravado, antes dos outros
  publicando    o lote marcado "publicando", com a trava de cadastro presa, antes de publicar
  renomeado     a pasta do cadastro no lugar, antes do manifesto do caso
  manifesto     o manifesto do caso gravado, antes do catálogo
  publicado     o lote publicado, com a trava presa, antes do estado final na fila
  terminado     o estado final gravado, antes de apagar as cópias da fila
  processo      o processo de extração com a tarefa na mão (modo processos): a Mesa morre e ele fica órfão
"""
import json
import os
from pathlib import Path
import sys
import threading
import time

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
import apoio_trava_processo  # noqa: E402
import cadastrar_documentos as cadastro  # noqa: E402
import fila_extracao  # noqa: E402

PONTOS = ('recebido', 'enfileirado', 'extraindo', 'extraido', 'publicando', 'renomeado', 'manifesto', 'publicado',
          'terminado', 'processo')


def tirar(nome):
    indice = sys.argv.index(nome)
    valor = sys.argv[indice + 1]
    del sys.argv[indice:indice + 2]
    return valor


def instalar(ponto, marca):
    if ponto not in PONTOS:
        raise SystemExit(f'ponto desconhecido: {ponto}')
    uma_vez = threading.Lock()

    def parar(**extra):
        if not uma_vez.acquire(blocking=False):
            time.sleep(600)  # another thread reached it too: it waits as well
        temporario = Path(f'{marca}.{os.getpid()}.tmp')  # atomic: the test sees it whole or not at all
        temporario.write_text(json.dumps({'ponto': ponto, **extra}), encoding='utf-8')
        os.replace(temporario, marca)
        time.sleep(600)  # killed here

    if ponto == 'recebido':
        def preparar_copias(*args, **kwargs):
            parar()
        cadastro.preparar_copias = preparar_copias
    elif ponto == 'enfileirado':
        real_iniciar = fila_extracao.Fila.iniciar

        def iniciar(self):
            if self.pasta.is_dir() and any(fila_extracao.ID_LOTE.fullmatch(p.name) for p in self.pasta.iterdir()):
                parar()
            return real_iniciar(self)
        fila_extracao.Fila.iniciar = iniciar
    elif ponto == 'extraindo':
        def extrair_item(*args, **kwargs):
            parar()
        cadastro.extrair_item = extrair_item
    elif ponto == 'extraido':
        real_mensagem = fila_extracao.Fila._mensagem

        def mensagem(self, executor, conteudo):
            real_mensagem(self, executor, conteudo)
            if conteudo.get('tipo') == 'resultado':
                parar()
        fila_extracao.Fila._mensagem = mensagem
    elif ponto in ('publicando', 'publicado'):
        real_publicar = fila_extracao.publicar_lote

        def publicar_lote(*args, **kwargs):
            if ponto == 'publicando':
                parar()
            resultado = real_publicar(*args, **kwargs)
            parar()
            return resultado
        fila_extracao.publicar_lote = publicar_lote
    elif ponto in ('renomeado', 'manifesto'):
        alvo = 'casos/alpha/manifesto.json' if ponto == 'renomeado' else 'casos/catalogo.json'
        real_atomico = cadastro._atomico

        def atomico(caminho, *args, **kwargs):
            if Path(caminho).as_posix().endswith(alvo):
                parar()
            return real_atomico(caminho, *args, **kwargs)
        cadastro._atomico = atomico
    elif ponto == 'terminado':
        real_limpar = fila_extracao.Fila._limpar_partes

        def limpar_partes(pasta):
            if (fila_extracao._ler(Path(pasta) / 'estado.json') or {}).get('estado') == 'publicado':
                parar()
            return real_limpar(pasta)
        fila_extracao.Fila._limpar_partes = staticmethod(limpar_partes)
    elif ponto == 'processo':
        real_iniciar_processo = fila_extracao._ExecutorProcesso.iniciar

        def iniciar_processo(self, *args, **kwargs):
            real_iniciar_processo(self, *args, **kwargs)
            parar(trabalhador=self.pid)
        fila_extracao._ExecutorProcesso.iniciar = iniciar_processo


def main():
    ponto, marca = tirar('--ponto'), tirar('--marca')
    instalar(ponto, marca)
    apoio_trava_processo.main()


if __name__ == '__main__':
    main()
