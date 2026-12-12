"""O apagamento definitivo da apuração inteira leva as marcas que o índice das conversas por apuração guardava dela.

A Mesa marca cada conversa em ``conversas/.por_caso/<apuração>/<id>`` (um arquivo vazio, feito quando a conversa é
criada). Depois de apagar a apuração inteira, as marcas e a pasta com o nome da apuração ficavam para sempre. Agora
saem na conclusão do apagamento, depois do ponto sem volta (``apagamento._tirar_do_indice``): só a marca vazia de
conversa que não está mais em ``conversas/``; o que não é marca fica, e nada disso falha o apagamento.

A cena é feita à mão, sem a Mesa. Dados sintéticos; sem rede."""
import contextlib
import errno
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from comum import escrever_json  # noqa: E402
import apagamento  # noqa: E402
import codex_apuracao  # noqa: E402
import lixeira  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
A, B, C, D, E, F = ('a' * 32, 'b' * 32, 'c' * 32, 'd' * 32, 'e' * 32, 'f' * 32)
ZERO = '0' * 32
NAO_SAIU = 'WARNING:vlado.apagamento:Apagamento definitivo {}: marcas das conversas no índice não removidas ({}); ninguém as lê, e elas ficam.'
FICOU = ('WARNING:vlado.apagamento:Apagamento definitivo {}: a pasta do índice das conversas desta apuração ficou, com {} '
         'item(ns) que não são marca de conversa apagada.')
DE_FORA = ('WARNING:vlado.apagamento:Apagamento definitivo {}: saíram do índice {} marca(s) de conversa que não estava(m) '
           'neste apagamento: {}. É o esperado para conversa apagada antes dele; nada a fazer. Só se uma delas teve a pasta '
           'movida à mão (deploy/BACKUP.md): apague a pasta movida, que não volta para a Mesa.')
LIGACAO = 'WARNING:vlado.apagamento:Apagamento definitivo {}: a pasta do índice das conversas é uma ligação; nada dela foi removido.'


@contextlib.contextmanager
def ligacao(link, alvo):
    """``link`` is a link to the folder ``alvo`` (Windows: a junction, which asks for no privilege)."""
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(alvo), str(link))
    else:
        link.symlink_to(alvo, target_is_directory=True)
    try:
        yield
    finally:
        os.rmdir(link) if os.name == 'nt' else link.unlink()


class MarcasDoIndiceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for caso in ('alpha', 'beta'):
            escrever_json(self.root / f'casos/{caso}/manifesto.json', {'id': caso, 'sintetico': True})
            (self.root / f'execucoes/{caso}/R001').mkdir(parents=True)
            (self.root / f'execucoes/{caso}/R001/sintetico.txt').write_text(caso, encoding='utf-8')
        escrever_json(self.root / 'casos/catalogo.json', {'casos': [{'id': 'alpha'}, {'id': 'beta'}]})
        self.indice = self.root / 'conversas' / apagamento.INDICE_POR_CASO
        self.conversa(A, 'alpha')
        self.conversa(B, 'alpha')
        self.conversa(D, 'beta')
        # C: marked in alpha and no longer in conversas/. It was deleted for good before the case, or whoever operates
        # the Mesa moved its folder out by hand (deploy/BACKUP.md): either way its mark marks nothing.
        codex_apuracao.indexar_conversa(self.root, 'alpha', C)
        (self.indice / '.completo').touch()  # the Mesa's own mark in the index: not a case

    def conversa(self, identificador, caso):
        """As the Mesa makes it: the conversation's folder first, then its mark in the index."""
        escrever_json(self.root / f'conversas/{identificador}/conversa.json',
                      {'id': identificador, 'caso': caso, 'titulo': 'Sintética', 'rodadas': ['R001']})
        codex_apuracao.indexar_conversa(self.root, caso, identificador)

    def no_indice(self):
        """Everything in the index, by its place: the size of a file, None for a folder."""
        return {p.relative_to(self.indice).as_posix(): p.stat().st_size if p.is_file() else None
                for p in sorted(self.indice.rglob('*'))}

    def na_lixeira(self, tipo='caso', **campos):
        item = lixeira.adicionar(self.root, tipo, 'alpha', 'Sintética', **campos)
        return item, apagamento.alcance(self.root, item['id'])['confirmacao']

    def apagar(self, item, confirmacao):
        return apagamento.apagar(self.root, item['id'], confirmacao, quem='admin')

    def apagada(self, item):
        """The deletion went through: the case's files, its line in the catalog and its trash item are gone, and the
        deletion record has its line."""
        for sobra in ('casos/alpha', 'execucoes/alpha', f'conversas/{A}', f'conversas/{B}'):
            self.assertFalse((self.root / sobra).exists(), sobra)
        self.assertEqual(json.loads((self.root / 'casos/catalogo.json').read_text(encoding='utf-8'))['casos'], [{'id': 'beta'}])
        self.assertEqual(lixeira.ativos(self.root), [])
        linhas = (self.root / apagamento.REGISTRO_APAGAMENTOS).read_text(encoding='utf-8').splitlines()
        self.assertEqual([json.loads(linha)['item_id'] for linha in linhas], [item['id']])
        self.assertFalse((self.root / apagamento.MANIFESTOS / f"{item['id']}.json").exists())

    def test_a_apuracao_inteira_leva_as_marcas_dela_e_a_pasta_com_o_nome_dela(self):
        self.assertEqual(self.no_indice(), {'.completo': 0, 'alpha': None, f'alpha/{A}': 0, f'alpha/{B}': 0, f'alpha/{C}': 0,
                                            'beta': None, f'beta/{D}': 0})
        item, confirmacao = self.na_lixeira()
        with self.assertLogs('vlado.apagamento', 'WARNING') as registro:
            self.assertEqual(self.apagar(item, confirmacao)['estado'], 'apagado')
        # The log names the mark that was of no conversation in this deletion, and only it: A and B went with the case.
        self.assertEqual(registro.output, [DE_FORA.format(item['id'], 1, C)])
        self.apagada(item)
        # The marks of its conversations, the one of the conversation that was gone before, and the folder named by the
        # case. The other case's mark and the Mesa's own are as they were.
        self.assertEqual(self.no_indice(), {'.completo': 0, 'beta': None, f'beta/{D}': 0})
        self.assertTrue((self.root / f'conversas/{D}/conversa.json').is_file())
        with self.assertNoLogs('vlado.apagamento', 'WARNING'):  # again, with nothing left: nothing to do, nothing to say
            apagamento._tirar_do_indice(self.root, {'id': item['id'], 'tipo': 'caso', 'caso': 'alpha'})
            self.assertEqual(apagamento.retomar(self.root)['concluidos'], 0)
        self.assertEqual(self.no_indice(), {'.completo': 0, 'beta': None, f'beta/{D}': 0})

    def test_as_marcas_nao_entram_no_alcance_nem_na_confirmacao(self):
        item, confirmacao = self.na_lixeira()
        alcance = apagamento.alcance(self.root, item['id'])
        self.assertEqual(alcance['totais']['arquivos'], 4)  # the case's file, the round's, and the two conversations
        self.assertFalse([raiz for raiz in alcance['raizes'] if apagamento.INDICE_POR_CASO in raiz])
        codex_apuracao.indexar_conversa(self.root, 'alpha', E)  # one more mark: the confirmation given still holds
        self.assertEqual(apagamento.alcance(self.root, item['id'])['confirmacao'], confirmacao)
        self.assertEqual(self.apagar(item, confirmacao)['estado'], 'apagado')
        self.assertFalse((self.indice / 'alpha').exists())

    def test_a_marca_de_conversa_que_esta_no_lugar_fica(self):
        # A mark never comes before its conversation (the Mesa makes the folder first): one whose conversation is there
        # may be of a case of the same id made after this one, and is not this deletion's to take.
        codex_apuracao.indexar_conversa(self.root, 'alpha', D)
        item, confirmacao = self.na_lixeira()
        with self.assertLogs('vlado.apagamento', 'WARNING') as registro:
            self.assertEqual(self.apagar(item, confirmacao)['estado'], 'apagado')
        self.assertEqual(registro.output, [FICOU.format(item['id'], 1), DE_FORA.format(item['id'], 1, C)])
        self.apagada(item)
        self.assertEqual(self.no_indice(), {'.completo': 0, 'alpha': None, f'alpha/{D}': 0, 'beta': None, f'beta/{D}': 0})

    def test_o_que_nao_e_marca_fica_e_a_pasta_com_ele(self):
        pasta = self.indice / 'alpha'
        (pasta / E).write_text('não é marca: tem conteúdo', encoding='utf-8')
        (pasta / F).mkdir()
        (pasta / 'anotacao.txt').touch()
        item, confirmacao = self.na_lixeira()
        with self.assertLogs('vlado.apagamento', 'WARNING') as registro:
            self.assertEqual(self.apagar(item, confirmacao)['estado'], 'apagado')
        self.assertEqual(registro.output, [FICOU.format(item['id'], 3), DE_FORA.format(item['id'], 1, C)])
        self.apagada(item)
        self.assertEqual(sorted(p.name for p in pasta.iterdir()), sorted([E, F, 'anotacao.txt']))
        self.assertEqual((pasta / E).read_text(encoding='utf-8'), 'não é marca: tem conteúdo')

    def test_a_conversa_e_a_rodada_apagadas_nao_mexem_no_indice(self):
        antes = self.no_indice()
        for tipo, campos in (('conversa', {'conversa': A, 'rodadas': []}), ('rodada', {'rodada': 'R001'})):
            with self.subTest(tipo=tipo):
                item, confirmacao = self.na_lixeira(tipo, **campos)
                with self.assertNoLogs('vlado.apagamento', 'WARNING'):
                    self.assertEqual(self.apagar(item, confirmacao)['estado'], 'apagado')
                self.assertEqual(self.no_indice(), antes)
        self.assertFalse((self.root / f'conversas/{A}').exists())

    def test_a_marca_que_o_sistema_nao_deixa_apagar_nao_falha_o_apagamento(self):
        real, tentadas = os.unlink, []

        def negar(caminho, *args, **kwargs):
            if Path(caminho).parent == self.indice / 'alpha':
                tentadas.append(Path(caminho).name)
                raise PermissionError(errno.EACCES, 'Permission denied', str(caminho))
            return real(caminho, *args, **kwargs)
        antes = self.no_indice()
        item, confirmacao = self.na_lixeira()
        with mock.patch.object(os, 'unlink', negar), self.assertLogs('vlado.apagamento', 'WARNING') as registro:
            self.assertEqual(self.apagar(item, confirmacao)['estado'], 'apagado')
        (linha,) = registro.output
        self.assertEqual(linha, NAO_SAIU.format(item['id'], 'PermissionError (EACCES)'))
        for proibido in (str(self.root), self.root.name, 'alpha', 'Permission denied', apagamento.INDICE_POR_CASO):
            self.assertNotIn(proibido, linha)
        self.assertEqual(tentadas, [A], 'uma tentativa, e a primeira falha encerra: as travas estão presas')
        self.apagada(item)
        self.assertEqual(self.no_indice(), antes)

    def test_a_marca_que_saiu_antes_da_falha_e_dita_mesmo_assim(self):
        real = os.unlink
        codex_apuracao.indexar_conversa(self.root, 'alpha', ZERO)  # sorts before the case's own: it leaves first

        def negar(caminho, *args, **kwargs):  # C, the other one that was not in this deletion: it does not leave
            if Path(caminho) == self.indice / 'alpha' / C:
                raise PermissionError(errno.EACCES, 'Permission denied', str(caminho))
            return real(caminho, *args, **kwargs)
        item, confirmacao = self.na_lixeira()
        with mock.patch.object(os, 'unlink', negar), self.assertLogs('vlado.apagamento', 'WARNING') as registro:
            self.assertEqual(self.apagar(item, confirmacao)['estado'], 'apagado')
        self.assertEqual(registro.output, [NAO_SAIU.format(item['id'], 'PermissionError (EACCES)'),
                                           DE_FORA.format(item['id'], 1, ZERO)])
        self.assertEqual(sorted(p.name for p in (self.indice / 'alpha').iterdir()), [C], 'a que não saiu não é dita')

    def test_muitas_marcas_de_fora_saem_em_linhas_de_vinte(self):
        outras = [f'{n:032x}' for n in range(1, 22)]  # 21 more, with C: 22 that were not in this deletion
        for outra in outras:
            codex_apuracao.indexar_conversa(self.root, 'alpha', outra)
        item, confirmacao = self.na_lixeira()
        with self.assertLogs('vlado.apagamento', 'WARNING') as registro:
            self.assertEqual(self.apagar(item, confirmacao)['estado'], 'apagado')
        self.assertEqual(apagamento.MARCAS_POR_LINHA, 20)
        self.assertEqual(registro.output, [DE_FORA.format(item['id'], 22, ', '.join(outras[:20])),
                                           DE_FORA.format(item['id'], 22, ', '.join([outras[20], C]))])
        for linha in registro.output:
            for proibido in (str(self.root), self.root.name, 'alpha', apagamento.INDICE_POR_CASO):
                self.assertNotIn(proibido, linha)
        self.assertFalse((self.indice / 'alpha').exists())

    def test_a_queda_antes_de_concluir_deixa_as_marcas_para_a_partida(self):
        real, vezes = apagamento._atualizar_registros, []

        def cai_na_primeira(root, item):
            vezes.append(1)
            if len(vezes) == 1:
                raise OSError(errno.EIO, 'Input/output error')
            return real(root, item)
        antes = self.no_indice()
        item, confirmacao = self.na_lixeira()
        with mock.patch.object(apagamento, '_atualizar_registros', cai_na_primeira):
            with self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaisesRegex(ValueError, 'não volta atrás'):
                self.apagar(item, confirmacao)
            self.assertEqual(self.no_indice(), antes)  # confirmed and not concluded: the marks wait with the rest
            with self.assertLogs('vlado.apagamento', 'WARNING') as registro:
                self.assertEqual(apagamento.retomar(self.root)['concluidos'], 1)
            # At the start the manifest read from the disk says which conversations were in the deletion: only C is told.
            self.assertEqual(registro.output, [DE_FORA.format(item['id'], 1, C)])
        self.apagada(item)
        self.assertEqual(self.no_indice(), {'.completo': 0, 'beta': None, f'beta/{D}': 0})

    def test_o_apagamento_que_volta_atras_nao_toca_nas_marcas(self):
        real, vezes = os.rename, []

        def falha_na_segunda(origem, destino):
            vezes.append(1)
            if len(vezes) == 2:
                raise OSError(errno.EIO, 'Input/output error')
            return real(origem, destino)
        antes = self.no_indice()
        item, confirmacao = self.na_lixeira()
        with mock.patch('apagamento.os.rename', side_effect=falha_na_segunda), \
                self.assertRaisesRegex(ValueError, 'continua na lixeira'):
            self.apagar(item, confirmacao)
        self.assertEqual(self.no_indice(), antes)
        for raiz in ('casos/alpha/manifesto.json', f'conversas/{A}/conversa.json', 'execucoes/alpha/R001/sintetico.txt'):
            self.assertTrue((self.root / raiz).is_file(), raiz)
        self.assertEqual([i['id'] for i in lixeira.ativos(self.root)], [item['id']])

    def test_a_pasta_do_indice_que_e_ligacao_fica_como_esta(self):
        fora = self.root / 'fora'
        for onde in ('a pasta da apuração no índice', 'o índice inteiro'):
            with self.subTest(onde=onde), tempfile.TemporaryDirectory() as outro:
                # What the link points at: files that look like marks of conversations that are gone.
                alvo = Path(outro).resolve() / ('alpha' if onde.startswith('a pasta') else 'indice')
                marcas = alvo if onde.startswith('a pasta') else alvo / 'alpha'
                marcas.mkdir(parents=True)
                (marcas / C).touch()
                (marcas / E).touch()
                link = self.indice / 'alpha' if onde.startswith('a pasta') else self.indice
                link.rename(fora)
                item, confirmacao = self.na_lixeira()
                with ligacao(link, alvo):
                    with self.assertLogs('vlado.apagamento', 'WARNING') as registro:
                        apagamento._tirar_do_indice(self.root, {'id': item['id'], 'tipo': 'caso', 'caso': 'alpha'})
                    self.assertEqual(registro.output, [LIGACAO.format(item['id'])])
                    self.assertEqual(sorted(p.name for p in marcas.iterdir()), [C, E])
                fora.rename(link)
                lixeira.salvar(self.root, [])

    def test_so_a_apuracao_inteira_e_so_um_nome_de_apuracao(self):
        antes = self.no_indice()
        for item in ({'id': E, 'tipo': 'conversa', 'caso': 'alpha', 'conversa': A}, {'id': E, 'tipo': 'rodada', 'caso': 'alpha'},
                     {'id': E, 'tipo': 'caso', 'caso': '../alpha'}, {'id': E, 'tipo': 'caso', 'caso': '.'},
                     {'id': E, 'tipo': 'caso', 'caso': ''}, {'id': E, 'tipo': 'caso', 'caso': None}, {'id': E, 'tipo': 'caso'}):
            with self.subTest(item=item), self.assertNoLogs('vlado.apagamento', 'WARNING'):
                apagamento._tirar_do_indice(self.root, item)
            self.assertEqual(self.no_indice(), antes)

    def test_o_roteiro_de_quem_opera_diz_que_a_marca_sai_com_a_apuracao_inteira(self):
        guia = (RAIZ / 'deploy' / 'BACKUP.md').read_text(encoding='utf-8')
        for frase in ('**Não mexa na marca do índice**', '**o apagamento definitivo da apuração inteira leva as marcas dela**',
                      '**A marca não guarda mais a resposta do passo 3 depois que a apuração inteira é apagada.**',
                      '**Só se devolve enquanto a apuração dela\n  existir.**', 'procure por `saíram do índice`'):
            self.assertEqual(guia.count(frase), 1, frase)


if __name__ == '__main__':
    unittest.main()
