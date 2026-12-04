"""Mesa com o ServidorAPI de verdade e o agente sintético, parada num PONTO escolhido de uma pergunta para ser morta
(critério 2 do lançamento; test_varredura_queda).

Uso: apoio_varredura_queda.py <pasta> <marca> <ponto>. Faz uma pergunta no caso 'alpha', escreve {"conversa": id} na
saída e, ao chegar ao ponto, grava <marca> ({"respondidas": chamadas que o agente já respondeu, isto é, cobradas}) e
espera ali até o teste matar o processo (TerminateProcess no Windows, SIGKILL no Linux). Dados sintéticos; sem rede.

Pontos:
  gerar:<etapa>:<passo>       dentro do provedor, antes de responder (a chamada não foi cobrada)
  depois_do_mes:<n>           a n-ésima chamada cobrada, no registro do mês e nos limites, antes do seu api_uso
  depois_do_registro:<n>      a n-ésima chamada cobrada, com o api_uso gravado, antes de somar na conversa
  etapa_aceita:<etapa>        a etapa aceita (a cópia do estado diz "aceita"), antes da resposta ao modelo
  publicada                   a revisão publicada, antes dos eventos e do fim
  fim                         no começo do _finish da rodada concluída
"""
import json
from pathlib import Path
import sys
import threading
import time

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
from agente_api_sintetico import AgenteSintetico, marcar  # noqa: E402
import codex_apuracao  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402
import fluxo_codex  # noqa: E402
from inferencia_api import ServidorAPI  # noqa: E402


def main():
    raiz, marca, ponto = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    nome, _, resto = ponto.partition(':')
    parar_em = None
    if nome == 'gerar':
        etapa, passo = resto.split(':')
        parar_em = (etapa, int(passo))
    agente = AgenteSintetico('anthropic', parar_em=parar_em, marca=marca)
    contagem = {'n': 0}
    trava = threading.Lock()

    def parar():
        marcar(marca, json.dumps({'respondidas': agente.respondidas}))
        time.sleep(600)  # killed here

    if nome == 'depois_do_registro':
        real = codex_apuracao.escrever_json
        alvo = f'api_uso_{int(resto):04}.json'

        def escrever_json(path, *args, **kwargs):
            resultado = real(path, *args, **kwargs)
            if Path(path).name == alvo:
                parar()
            return resultado
        codex_apuracao.escrever_json = escrever_json
    elif nome == 'depois_do_mes':
        real_limites = Conversas._aplicar_limites

        def aplicar_limites(self, *args, **kwargs):
            resultado = real_limites(self, *args, **kwargs)
            with trava:
                contagem['n'] += 1
                vez = contagem['n']
            if vez == int(resto):
                parar()
            return resultado
        Conversas._aplicar_limites = aplicar_limites
    elif nome == 'etapa_aceita':
        real_checkpoint = fluxo_codex.Fluxo.checkpoint

        def checkpoint(self, state='executando', fecho=False):
            real_checkpoint(self, state, fecho)
            if fecho and self.stage == resto and resto in self.accepted:
                parar()
        fluxo_codex.Fluxo.checkpoint = checkpoint
    elif nome == 'publicada':
        real_finalize = fluxo_codex.Fluxo.finalize

        def finalize(self, *args, **kwargs):
            resultado = real_finalize(self, *args, **kwargs)
            parar()
            return resultado
        fluxo_codex.Fluxo.finalize = finalize
    elif nome == 'fim':
        real_finish = Conversas._finish

        def finish(self, identifier, status):
            if status == 'concluido':
                parar()
            return real_finish(self, identifier, status)
        Conversas._finish = finish
    elif nome != 'gerar':
        raise SystemExit(f'ponto desconhecido: {ponto}')

    manager = Conversas(raiz, lambda root, callback: ServidorAPI(root, callback,
                                                                 criar_provedor=lambda inferencia, chave: agente))
    conversa = manager.perguntar({'caso': 'alpha', 'pergunta': 'Pergunta técnica sintética.'})['conversa']
    print(json.dumps({'conversa': conversa}), flush=True)
    time.sleep(600)


if __name__ == '__main__':
    main()
