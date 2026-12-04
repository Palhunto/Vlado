"""O apagamento confirmado de um caso, para o exemplo cuja remoção não terminou (decisão do Maestro de 04/12/2026;
CONTRATO_PRIMEIRO_USO, seções 1 e 3): ``apagamento.caso_confirmado`` e ``exemplo.remocao_confirmada``.

Os testes curtos, sem montagem do exemplo, ficam aqui, na suíte rápida. Os que montam o exemplo (cerca de 16 s cada no
Windows) estão em ``test_exemplo_partida``, na suíte lenta. Só dados sintéticos, sem modelo e sem rede.
"""
import errno
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import apagamento  # noqa: E402
import exemplo  # noqa: E402


class CasoConfirmadoTest(unittest.TestCase):
    """``apagamento.caso_confirmado``: by the manifests and the deletion record, with no example on the disk."""

    CASO, OUTRO = 'exemplo_' + 'a' * 32, 'exemplo_' + 'b' * 32

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def item(self, caso, numero, tipo='caso'):
        extra = {'conversa': 'c' * 32} if tipo == 'conversa' else {'rodada': 'R001'} if tipo == 'rodada' else {}
        return {'id': f'{numero:032x}', 'tipo': tipo, 'caso': caso, 'conversa': None, 'rodada': None, **extra}

    RESUMO = {'conversas': [], 'rodadas': [], 'categorias': {}, 'totais': {'arquivos': 0, 'pastas': 0, 'bytes': 0},
              'confirmacao': 'f' * 64}

    def manifesto(self, item, fase):
        origem = {'caso': f'casos/{item["caso"]}', 'conversa': f'conversas/{"c" * 32}',
                  'rodada': f'execucoes/{item["caso"]}/R001'}[item['tipo']]
        apagamento._gravar_manifesto(self.root, {
            'esquema': 1, 'item': item, 'fase': fase, 'quem': 'teste', 'em_utc': '2026-12-04T12:00:00+00:00',
            'raizes': [[origem, f'{origem.split("/")[0]}/{apagamento.QUARENTENA}/{item["id"]}/0']], 'resumo': dict(self.RESUMO)})

    def test_so_o_apagamento_do_caso_inteiro_que_passou_do_ponto_sem_volta(self):
        confirmado = apagamento.caso_confirmado
        self.assertFalse(confirmado(self.root, self.CASO))  # nothing on the disk
        self.manifesto(self.item(self.CASO, 1), 'renomeando')  # it may still go back
        self.manifesto(self.item(self.CASO, 2, 'conversa'), 'removendo')  # a conversation of it, not the case
        self.manifesto(self.item(self.CASO, 3, 'rodada'), 'removendo')
        self.manifesto(self.item(self.OUTRO, 4), 'removendo')  # another case
        (self.root / apagamento.MANIFESTOS / f'{5:032x}.json').write_bytes(b'\x00' * 40)  # one that cannot be read
        (self.root / apagamento.MANIFESTOS / 'solto.txt').write_text('x', encoding='utf-8')
        self.assertFalse(confirmado(self.root, self.CASO))
        self.assertTrue(confirmado(self.root, self.OUTRO))
        self.assertTrue(exemplo.remocao_confirmada(self.root, self.OUTRO))
        self.assertFalse(exemplo.remocao_confirmada(self.root, self.CASO))
        self.manifesto(self.item(self.CASO, 1), 'removendo')  # the point of no return
        self.assertTrue(confirmado(self.root, self.CASO))
        self.assertTrue(exemplo.remocao_confirmada(self.root, self.CASO))

    def test_o_registro_de_apagamentos_responde_depois_que_o_manifesto_sai(self):
        confirmado = apagamento.caso_confirmado
        apagamento._registrar(self.root, self.item(self.CASO, 2, 'rodada'), 'teste', self.RESUMO)  # a round of it only
        self.assertFalse(confirmado(self.root, self.CASO))
        apagamento._registrar(self.root, self.item(self.CASO, 1), 'teste', self.RESUMO)
        self.assertTrue(confirmado(self.root, self.CASO))
        self.assertFalse(confirmado(self.root, self.OUTRO))
        # A real case's id may be used again: the example's helper answers only for an example's id.
        apagamento._registrar(self.root, self.item('alpha', 3), 'teste', self.RESUMO)
        self.assertTrue(confirmado(self.root, 'alpha'))
        self.assertFalse(exemplo.remocao_confirmada(self.root, 'alpha'))
        self.assertFalse(exemplo.remocao_confirmada(self.root, None))

    def test_o_que_nao_se_le_nao_e_resposta(self):
        self.manifesto(self.item(self.CASO, 1), 'removendo')
        with patch.object(apagamento, '_nomes', side_effect=PermissionError(errno.EACCES, 'Permission denied')):
            with self.assertRaises(OSError):
                apagamento.caso_confirmado(self.root, self.CASO)
            self.assertFalse(exemplo.remocao_confirmada(self.root, self.CASO), 'na dúvida nada é registrado')
        (self.root / apagamento.MANIFESTOS / f'{1:032x}.json').unlink()
        with patch.object(apagamento, '_linhas_do_registro', side_effect=PermissionError(errno.EACCES, 'Permission denied')):
            with self.assertRaises(OSError):
                apagamento.caso_confirmado(self.root, self.CASO)
            self.assertFalse(exemplo.remocao_confirmada(self.root, self.CASO))


if __name__ == '__main__':
    unittest.main()
