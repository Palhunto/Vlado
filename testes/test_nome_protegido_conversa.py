"""O nome recebido de documento de fonte protegida também não sai da conversa (B2 da Coruja no nome protegido).

``codex-eventos`` manda só a conversa, sem a apuração; os eventos guardados (a fonte com ``nome_documento``, a resposta do modelo) foram gravados antes
de o documento virar fonte protegida. Marca o documento depois e confere os eventos, o acervo e a retomada da conversa, para o convidado e para a
redação. Sem modelo e sem rede.
"""
import json
from pathlib import Path
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import caderno
import fonte_protegida
import interface_pesquisa
import origens
from agente_fluxo_fixture import encerrar_gerenciador, esperar, PRAZO_DA_PREPARACAO_S
from codex_apuracao import ACTIVE, Conversas
import test_codex_integracao as base

CONTA = {'id': 'conta-ana', 'nome': 'Ana Lima'}
CONVIDADO = 'convidado-1'


class NomeProtegidoNaConversaTest(unittest.TestCase):
    setUp = base.CodexIntegrationTest.setUp  # os dois casos sintéticos e o gerenciador das conversas
    tool = base.CodexIntegrationTest.tool

    def conversa_do_convidado(self):
        identificador = self.manager.perguntar({'caso': 'alpha', 'pergunta': 'Pergunta técnica sintética.'}, dono=CONVIDADO)['conversa']
        meta = lambda: self.manager.contexts[identificador]['meta']
        esperar(lambda: meta().get('turn_id') or meta()['estado'] not in ACTIVE, PRAZO_DA_PREPARACAO_S)
        return identificador

    def test_eventos_acervo_e_retomada_saem_sem_o_nome_depois_da_marcacao_inclusive_ao_convidado(self):
        identificador = self.conversa_do_convidado()
        doc = self.manager.contexts[identificador]['manifest']['documentos'][0]
        nome, arquivo = doc['nome_recebido'], Path(doc['arquivo']).name
        acha = self.tool(identificador, 'buscar', consulta='Alfabeto')
        self.tool(identificador, 'ler', referencia=acha['resultados'][0]['referencia'])
        self.manager.rpc.emit('item/agentMessage/delta', {'itemId': 'm1', 'delta': f'Segundo {nome} (arquivo {arquivo}), o valor é 123.'})
        antes = json.dumps(self.manager.eventos(identificador, dono=CONVIDADO), ensure_ascii=False)
        self.assertIn(nome, antes, 'controle: antes da marcação o nome está nos eventos guardados')
        self.assertTrue(any(e['tipo'] == 'fonte' for e in self.manager.eventos(identificador, dono=CONVIDADO)['eventos']))
        docs = caderno.documentos(self.root, 'alpha')
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': doc['id'],
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({doc['id']}))
        for papel, dono in (('convidado', CONVIDADO), ('redação', None)):
            resposta = self.manager.eventos(identificador, dono=dono)
            texto = json.dumps(resposta, ensure_ascii=False)
            self.assertNotIn(nome, texto, f'{papel}: o nome recebido apareceu nos eventos')
            self.assertNotIn(arquivo, texto, f'{papel}: o nome do arquivo apareceu nos eventos')
            self.assertIn('Documento de fonte protegida', texto)
        encerrado = self.manager.contexts[identificador]
        self.manager.cancelar(identificador)
        restaurada = Conversas(self.root, base.FakeServer)
        self.addCleanup(encerrar_gerenciador, restaurada)
        for dono in (CONVIDADO, None):
            texto = json.dumps(restaurada.eventos(identificador, dono=dono), ensure_ascii=False)
            self.assertNotIn(nome, texto, 'a retomada da conversa guardada traz o nome')
            self.assertNotIn(arquivo, texto)
        self.assertEqual(docs['documentos'][0]['nome_recebido'], nome, 'o manifesto não muda')
        self.assertIsNotNone(encerrado)

    def test_o_servidor_acha_a_apuracao_na_propria_conversa_quando_o_pedido_so_traz_a_conversa(self):
        self.assertEqual(interface_pesquisa._caso_da_resposta({'conversa': 'Cabc', 'cursor': 0}, {'conversa': {'caso': 'alpha'}}), 'alpha')
        self.assertEqual(interface_pesquisa._caso_da_resposta({'caso': 'beta'}, {'conversa': {'caso': 'alpha'}}), 'beta')
        self.assertIsNone(interface_pesquisa._caso_da_resposta({}, {'eventos': []}))
        self.assertIsNone(interface_pesquisa._caso_da_resposta('x', None))


if __name__ == '__main__':
    unittest.main()
