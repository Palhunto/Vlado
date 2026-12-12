"""Item 8 (primeiro uso): o portão no exemplo (autorizacao.conferir; decisão B(a) do Maestro).

No próprio exemplo, conferido pela marca do servidor e pela origem 'exemplo' do registro de contas, a pessoa age como
responsável em qualquer papel; numa apuração real o papel vale como sempre (o mesmo leitor só lê). O que tiraria o
exemplo da dona é recusado nele, e ele não recebe documentos (exemplo_sem_documentos). Nada que a tela manda faz de um
caso um exemplo. Sem modelo e sem rede.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import acesso  # noqa: E402
import autorizacao  # noqa: E402
from comum import escrever_json  # noqa: E402
from test_acesso import DuasRedacoes  # noqa: E402

EXEMPLO = 'exemplo_' + 'a' * 32
MODO = 'local-contas'


class PortaoNoExemploTest(DuasRedacoes):
    def setUp(self):
        super().setUp()
        self.leitor_a = self.pessoa('Leitora A', 'leitora.a', 'leitor', self.a, casos=['caso_a'])
        acesso.registrar_exemplo(self.root, EXEMPLO, self.leitor_a)
        self.marcar(EXEMPLO, self.leitor_a)

    def marcar(self, caso, conta):
        escrever_json(self.root / 'casos' / caso / 'exemplo.json', {'esquema': 1, 'conta': conta, 'versao_pacote': '1',
                                                                     'pacote_sha256': '0' * 64})

    def conferir(self, login, operacao, dados):
        return autorizacao.conferir(self.root, MODO, self.principal(login), operacao, dados)

    def recusa(self, login, operacao, dados):
        with self.assertRaises(autorizacao.Recusa) as contexto:
            self.conferir(login, operacao, dados)
        return contexto.exception

    def test_no_proprio_exemplo_a_leitora_age_como_responsavel(self):
        for operacao in ('achados-revisao-salvar', 'redacao-revisar', 'hipoteses-criar', 'diligencias-criar'):
            with self.subTest(operacao=operacao):
                self.conferir('leitora.a', operacao, {'caso': EXEMPLO})

    def test_numa_apuracao_real_a_mesma_leitora_so_le(self):
        self.conferir('leitora.a', 'inventario', {'caso': 'caso_a'})
        for operacao in ('achados-revisao-salvar', 'redacao-revisar', 'hipoteses-criar'):
            with self.subTest(operacao=operacao):
                self.assertEqual(self.recusa('leitora.a', operacao, {'caso': 'caso_a'}).status, 403)

    def test_o_que_tiraria_o_exemplo_da_dona_e_recusado_e_sem_documentos(self):
        for operacao in ('caso-incluir', 'caso-retirar', 'caso-responsavel', 'excluir', 'fontes-web-capturar', 'fontes-web-sites'):
            with self.subTest(operacao=operacao):
                self.assertEqual(self.recusa('leitora.a', operacao, {'caso': EXEMPLO}).status, 403)
        for operacao in ('cadastrar', 'preparar-pdfs'):
            with self.subTest(operacao=operacao):
                recusa = self.recusa('rep.a', operacao, {'caso': self.exemplo_do_reporter()})
                self.assertEqual((recusa.status, recusa.codigo), (400, 'exemplo_sem_documentos'))
                self.assertEqual(recusa.corpo['erro'], autorizacao.SEM_DOCUMENTOS)

    def exemplo_do_reporter(self):
        caso = 'exemplo_' + 'b' * 32
        if not acesso.exemplos_da_conta(self.root, self.rep_a):
            acesso.registrar_exemplo(self.root, caso, self.rep_a)
            self.marcar(caso, self.rep_a)
        return caso

    def test_nada_da_tela_faz_de_um_caso_um_exemplo(self):
        self.marcar('caso_a', self.leitor_a)  # a mark file on a real case does not count: its origin is 'mesa'
        self.assertEqual(self.recusa('leitora.a', 'hipoteses-criar', {'caso': 'caso_a'}).status, 403)
        self.assertIn(self.recusa('leitora.a', 'hipoteses-criar', {'caso': ['caso_a', EXEMPLO]}).status, (400, 403))

    def test_a_elevacao_vale_so_para_o_caso_resolvido(self):
        """N1 of the Coruja on be9f66d: {caso: exemplo, lote: of caso_a} must not carry the dono's column to caso_a. The
        scene uses a lote-resolved rule where the reader has no cell (the real fila is open to everyone)."""
        from unittest.mock import patch
        regra = autorizacao.Regra(frozenset({'lote', 'caso'}), 'E', {**dict.fromkeys(autorizacao.PAPEIS, '—'), 'dono': 'sim'})
        with patch.dict(autorizacao._REGRAS, {'sonda-lote': regra}), \
                patch.object(autorizacao, '_lote', lambda root, lote: 'caso_a'):
            self.assertEqual(self.recusa('leitora.a', 'sonda-lote', {'caso': EXEMPLO, 'lote': 'f' * 32}).status, 403)
            self.conferir('leitora.a', 'sonda-lote', {'caso': EXEMPLO})  # the example itself keeps the elevation

    def test_a_marca_precisa_bater_com_quem_criou(self):
        """N2 of the Coruja on be9f66d: the mark is crossed with criado_por of the accounts store."""
        outro = 'exemplo_' + 'c' * 32
        acesso.registrar_exemplo(self.root, outro, self.rep_a)
        self.marcar(outro, self.leitor_a)  # a mark naming the reader on the reporter's example
        with acesso._bd(self.root, escrever=True) as tx:  # even if the reader took part in it
            tx.ex('INSERT INTO participacoes (caso, conta, incluida_por, incluida_em, origem) VALUES (?, ?, ?, ?, ?)',
                  outro, self.leitor_a, self.dono_a, '2026-11-28T00:00:00+00:00', 'inclusao')
        self.assertFalse(autorizacao.exemplo_da_conta(self.root, outro, self.leitor_a))
        self.assertEqual(self.recusa('leitora.a', 'hipoteses-criar', {'caso': outro}).status, 403)

    def test_ninguem_mais_alcanca_o_exemplo(self):
        for login in ('dona.a', 'rep.a', 'dono.b'):
            with self.subTest(login=login):
                self.assertIn(self.recusa(login, 'inventario', {'caso': EXEMPLO}).status, (400, 403, 404))

    def test_a_conversa_e_lida_uma_vez_e_a_recusa_do_exemplo_vale_mesmo_com_a_leitura_falhando(self):
        """R3 of the Coruja on 496e431: the authorization read the conversation twice, once to know whether the
        request is in the example and once to check the access. A first read that failed (no case, so not the example)
        and a second that worked let the request through under the account's own column, outside the example's
        refusals. Today the two operations refused in the example that resolve a conversation (excluir,
        codex-documentos-cadastrar) also require 'caso', which decides the example by itself; the scene uses a probe
        rule resolved by the conversation alone, as the next rule like that would be. Now the conversation is read
        once, and that reading answers both."""
        from unittest.mock import patch
        import codex_apuracao
        exemplo, conversa = self.exemplo_do_reporter(), 'c' * 32
        escrever_json(self.root / 'conversas' / conversa / 'conversa.json',
                      {'id': conversa, 'caso': exemplo, 'dono': None})
        regra = autorizacao.Regra(frozenset({'conversa'}), 'E',
                                  {**dict.fromkeys(autorizacao.PAPEIS, '—'), 'dono': 'sim', 'reporter': 'sim'})
        ler, lidas = codex_apuracao.ler_conversa, []

        def primeira_falha(pasta, *args, **kwargs):  # the authorization reads it by ler_conversa (over the queda-fsync)
            lidas.append(pasta)
            if len(lidas) == 1:
                raise OSError(5, 'Input/output error')
            return ler(pasta, *args, **kwargs)
        pedido = {'conversa': conversa}
        recusadas = autorizacao.RECUSADAS_NO_EXEMPLO | {'sonda-conversa'}
        with patch.dict(autorizacao._REGRAS, {'sonda-conversa': regra}), \
                patch.object(autorizacao, 'RECUSADAS_NO_EXEMPLO', recusadas):
            self.assertEqual(self.recusa('rep.a', 'sonda-conversa', pedido).status, 403)  # the example's refusal
            with patch.object(autorizacao, 'exemplo_da_conta', lambda *args: False):
                self.conferir('rep.a', 'sonda-conversa', pedido)  # what that refusal holds back: the own cell
            with patch.object(codex_apuracao, 'ler_conversa', primeira_falha):
                recusa = self.recusa('rep.a', 'sonda-conversa', pedido)
        self.assertEqual((recusa.status, recusa.codigo), (400, 'conversa_indisponivel'))
        self.assertEqual(len(lidas), 1)

if __name__ == '__main__':
    unittest.main()
