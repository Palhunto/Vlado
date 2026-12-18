"""Mesa com o ServidorAPI de verdade e o agente sintético, com perguntas paradas no meio de etapas, para ser morta
(QA da Sonda sobre 96857ca7, 18/12/2026; test_reinicio_orfa).

Uso: apoio_reinicio_orfa.py <pasta> <marca> <conta> <etapa:passo> [<etapa:passo> ...]. Para cada ponto, na ordem, faz uma
pergunta no caso 'alpha' pela conta <conta> e espera que ela pare ali, dentro do provedor, antes de responder (a chamada
não foi cobrada); só então faz a seguinte. Com todas paradas, grava <marca> ({"conversas": [ids, na ordem dos pontos]}) e
espera até o teste matar o processo (TerminateProcess no Windows, SIGKILL no Linux). Dados sintéticos; sem rede.
"""
import json
from pathlib import Path
import sys
import threading
import time

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
from agente_api_sintetico import AgenteSintetico, marcar, turno  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402
from inferencia_api import ServidorAPI  # noqa: E402


class AgenteQueSegura(AgenteSintetico):
    """Holds one call at the point it is told: the next call that reaches it, which is the question asked last, since
    the earlier ones are already held further on."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.segurar = None
        self.paradas = threading.Semaphore(0)

    def gerar(self, **kwargs):
        with self.lock:
            prender = self.segurar is not None and turno(kwargs['historico']) == self.segurar
            if prender:
                self.segurar = None
        if prender:
            self.paradas.release()
            time.sleep(600)  # killed here
        return super().gerar(**kwargs)


def main():
    raiz, marca, conta, pontos = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4:]
    agente = AgenteQueSegura('anthropic')
    manager = Conversas(raiz, lambda root, callback: ServidorAPI(root, callback,
                                                                 criar_provedor=lambda inferencia, chave: agente))
    conversas = []
    for numero, ponto in enumerate(pontos, 1):
        etapa, passo = ponto.split(':')
        with agente.lock:
            agente.segurar = (etapa, int(passo))
        conversas.append(manager.perguntar({'caso': 'alpha', 'pergunta': f'Pergunta sintética {numero}.'},
                                           conta=conta)['conversa'])
        if not agente.paradas.acquire(timeout=120):
            raise SystemExit(f'a pergunta {numero} não chegou a {ponto}')
    marcar(marca, json.dumps({'conversas': conversas}))
    time.sleep(600)


if __name__ == '__main__':
    main()
