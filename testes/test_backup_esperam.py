"""O backup nomeia o apagamento que espera uma pessoa: manifesto que não se lê, parte que não está em lugar nenhum, pasta
que não se lista, quarentena sem manifesto. Só avisa: se o backup espera ou não é decidido como antes. Dados sintéticos; sem
rede."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import backup  # noqa: E402

ITEM, OUTRO = 'a' * 32, 'b' * 32


class Cenario(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / 'dados'
        for pasta in ('casos/alpha', 'conversas', 'execucoes', backup.MANIFESTOS_DO_APAGAMENTO):
            (self.root / pasta).mkdir(parents=True)
        (self.root / 'casos/alpha/doc.txt').write_text('sintético', encoding='utf-8')
        self.manifesto = self.root / backup.MANIFESTOS_DO_APAGAMENTO / f'{ITEM}.json'
        self.destino = f'casos/.apagando/{ITEM}/0'

    def gravar(self, fase, **mudanca):
        self.manifesto.write_text(json.dumps({'fase': fase, 'item': {'id': ITEM, 'tipo': 'caso', 'caso': 'alpha'},
                                              'raizes': [['casos/alpha', self.destino]], **mudanca}), encoding='utf-8')

    def feito(self):
        """(what the operator reads in stderr, the warnings inside the package), from a real backup."""
        erro = io.StringIO()
        with contextlib.redirect_stderr(erro):
            arquivo = backup.criar(self.root, self.base / 'copias')
        with tarfile.open(arquivo) as pacote:
            avisos = json.loads(pacote.extractfile(backup.MANIFESTO).read())['avisos']
        return erro.getvalue(), avisos


class EsperamTest(Cenario):
    def test_sem_nada_esperando_nao_avisa(self):
        self.assertEqual(self.feito(), ('', []))
        self.gravar(backup.FASE_REMOVENDO)
        (self.root / self.destino).mkdir(parents=True)
        self.assertEqual(self.feito(), ('', []))
        (self.root / self.destino).rmdir()  # in removendo, the roots already removed are nowhere: that is how it goes
        (self.root / 'casos/alpha/doc.txt').unlink()
        (self.root / 'casos/alpha').rmdir()
        self.assertEqual(backup._conflitos(self.root), [])

    def test_o_manifesto_que_nao_se_le_ou_nao_se_reconhece_e_nomeado(self):
        bom = {'fase': 'conflito', 'item': {'id': ITEM, 'caso': 'alpha'}, 'raizes': []}
        for conteudo in (b'{', b'', b'\0' * 60, b'[]', b'null', b'{}', *(json.dumps({**bom, **m}).encode() for m in (
                {'fase': 'fase_nova'}, {'item': {'id': OUTRO}}, {'item': None}, {'raizes': 3}, {'raizes': [['so um']]}))):
            with self.subTest(conteudo=conteudo):
                self.manifesto.write_bytes(conteudo)
                erro, avisos = self.feito()
                self.assertEqual(len(avisos), 1, avisos)
                for texto in (erro, avisos[0]):
                    self.assertIn(ITEM, texto)
                    self.assertIn('espera uma pessoa', texto)
                    self.assertNotIn('alpha', texto)

    def test_o_renomeando_que_nao_se_le_avisa_e_a_espera_nao_muda(self):
        self.gravar(backup.FASE_RENOMEANDO)
        self.assertEqual(backup._apagamentos_renomeando(self.root), [self.manifesto], 'controle: legível, o backup espera')
        self.assertEqual(backup._conflitos(self.root), [])
        ler = Path.read_bytes

        def negado(caminho):
            if caminho == self.manifesto:
                raise PermissionError(13, 'Permission denied')
            return ler(caminho)
        with mock.patch.object(Path, 'read_bytes', negado):
            self.assertEqual(backup._apagamentos_renomeando(self.root), [], 'como antes: não espera')
            avisos = backup._conflitos(self.root)
        self.assertEqual(len(avisos), 1)
        self.assertIn(ITEM, avisos[0])
        self.assertIn('PermissionError', avisos[0])

    def test_o_conflito_diz_so_o_item_e_quantas_partes(self):
        self.gravar(backup.FASE_CONFLITO)
        (self.root / self.destino).mkdir(parents=True)
        erro, avisos = self.feito()
        self.assertEqual(len(avisos), 1)
        for texto in (erro, avisos[0]):
            for trecho in ('apagamento em conflito', ITEM, 'apuração conhecida', '1 parte(s)', 'ficou de fora'):
                self.assertIn(trecho, texto)
            self.assertNotIn('alpha', texto)

    def test_a_parte_que_nao_esta_em_lugar_nenhum_avisa_nas_duas_fases(self):
        for fase in (backup.FASE_RENOMEANDO, backup.FASE_CONFLITO):
            with self.subTest(fase=fase):
                self.gravar(fase, raizes=[['casos/alpha', self.destino], ['casos/sumida', f'casos/.apagando/{ITEM}/1']])
                avisos = [a for a in backup._conflitos(self.root) if 'não está(ão) no lugar' in a]
                self.assertEqual(len(avisos), 1)
                self.assertIn(f'1 parte(s) do item {ITEM}', avisos[0])
                self.assertNotIn('sumida', avisos[0])

    def test_a_parte_que_nao_se_ve_nao_conta_como_ausente(self):
        self.gravar(backup.FASE_RENOMEANDO)
        lstat = os.lstat

        def negado(caminho, *a, **k):
            if os.fspath(caminho) == os.fspath(self.root / 'casos/alpha'):
                raise PermissionError(13, 'Permission denied')
            return lstat(caminho, *a, **k)
        with mock.patch.object(backup.os, 'lstat', negado):
            avisos = backup._conflitos(self.root)
        self.assertEqual(len(avisos), 1)
        self.assertIn('PermissionError', avisos[0])

    def test_a_pasta_que_nao_se_lista_avisa_com_o_nome_dela(self):
        for relativo in (backup.MANIFESTOS_DO_APAGAMENTO, 'casos/.apagando', 'conversas/.apagando', 'execucoes/.apagando'):
            with self.subTest(relativo=relativo):
                scandir = os.scandir

                def negado(caminho='.', alvo=self.root / relativo, scandir=scandir):
                    if Path(caminho) == alvo:
                        raise PermissionError(13, 'Permission denied')
                    return scandir(caminho)
                with mock.patch.object(backup.os, 'scandir', negado):
                    avisos = backup._conflitos(self.root)
                self.assertEqual(len(avisos), 1)
                self.assertIn(relativo, avisos[0])
                self.assertIn('não se lista', avisos[0])

    def test_a_quarentena_sem_manifesto_e_nomeada_e_fica_fora_do_pacote(self):
        original = self.root / 'casos/.apagando' / OUTRO / '0/original.txt'
        original.parent.mkdir(parents=True)
        original.write_text('original', encoding='utf-8')
        (self.root / 'casos/.apagando/nao-e-um-item').mkdir()
        erro, avisos = self.feito()
        self.assertEqual(len(avisos), 1)
        for texto in (erro, avisos[0]):
            self.assertIn(f'casos/.apagando/{OUTRO}', texto)
            self.assertIn('pode ter o original', texto)
        with tarfile.open(next((self.base / 'copias').iterdir())) as pacote:
            self.assertFalse([n for n in pacote.getnames() if '.apagando' in n])

    def test_a_quarentena_vazia_nao_espera_ninguem_e_na_duvida_o_backup_avisa(self):
        """P84 (a), R3 (publicado): a pasta do item sem nada dentro, que sobra quando o rmdir falha, não guarda nada, e a
        partida a remove. O backup não a nomeia. Com algo dentro, sem dar para listar, sendo arquivo ou link: avisa."""
        vazia = self.root / 'casos/.apagando' / OUTRO
        vazia.mkdir(parents=True)
        self.assertEqual(self.feito(), ('', []))
        (vazia / '0').mkdir()  # an empty part inside is not the empty folder: something was set aside there
        self.assertEqual(len(backup._conflitos(self.root)), 1)
        (vazia / '0').rmdir()
        scandir = os.scandir

        def negado(caminho='.'):
            if Path(caminho) == vazia:
                raise PermissionError(13, 'Permission denied')
            return scandir(caminho)
        with mock.patch.object(backup.os, 'scandir', negado):
            self.assertEqual(len(backup._conflitos(self.root)), 1, 'a que não se lista pode ter algo')
        self.assertEqual(backup._conflitos(self.root), [])
        vazia.rmdir()
        vazia.write_bytes(b'')  # a file where the folder should be
        self.assertEqual(len(backup._conflitos(self.root)), 1)
        vazia.unlink()
        alvo = self.root / 'casos/vazio_de_outro'
        alvo.mkdir()
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(alvo), str(vazia))
        else:
            os.symlink(alvo, vazia)
        self.addCleanup(lambda: os.path.lexists(vazia) and (os.rmdir(vazia) if os.name == 'nt' else os.unlink(vazia)))
        self.assertEqual(len(backup._conflitos(self.root)), 1, 'o link para uma pasta vazia não é a pasta vazia')

    def test_o_aviso_diz_se_a_apuracao_e_conhecida_e_nunca_qual(self):
        self.manifesto.write_bytes(b'{')
        (self.root / 'casos/.apagando' / OUTRO / '0').mkdir(parents=True)
        lixo, registro = self.root / 'lixeira/registro.json', self.root / 'lixeira/apagamentos.jsonl'

        def conhecidas():
            avisos = backup._conflitos(self.root)
            self.assertNotIn('beta', ' '.join(avisos))
            self.assertEqual(len(avisos), 2)
            return ['apuração conhecida' in a for a in avisos]
        for conteudo in (None, b'', b'[]', b'{"itens": [{}]}', b'{"itens": [{"id": "%s", "caso": "../beta"}]}' % ITEM.encode()):
            if conteudo is not None:
                lixo.write_bytes(conteudo)
            self.assertEqual(conhecidas(), [False, False], conteudo)
        registro.write_bytes(b'{cortada\n' + json.dumps({'item_id': OUTRO, 'caso': 'beta'}).encode() + b'\n')
        self.assertEqual(conhecidas(), [False, True])
        lixo.write_text(json.dumps({'itens': [{'id': ITEM, 'caso': 'beta'}]}), encoding='utf-8')
        self.assertEqual(conhecidas(), [True, True])

    def test_tres_que_esperam_sao_tres_avisos(self):
        self.manifesto.write_bytes(b'{')
        for volume in ('conversas', 'execucoes'):
            (self.root / volume / '.apagando' / OUTRO / '0').mkdir(parents=True)
        self.assertEqual(len(backup._conflitos(self.root)), 3)


class StderrTest(Cenario):
    """N3 da Coruja sobre o fd91262: o aviso não derruba o backup, e nunca vai para o stdout, onde o pacote é escrito."""

    def test_o_stderr_fechado_ausente_ou_quebrado_nao_derruba_o_backup(self):
        self.manifesto.write_bytes(b'{')
        fechado = io.StringIO()
        fechado.close()
        quebrado = mock.Mock(write=mock.Mock(side_effect=BrokenPipeError(32, 'Broken pipe')))
        for nome, stderr in (('fechado', fechado), ('quebrado', quebrado), ('ausente', None)):
            with self.subTest(nome=nome):
                saida = io.StringIO()
                with mock.patch.object(backup.sys, 'stderr', stderr), contextlib.redirect_stdout(saida):
                    arquivo = backup.criar(self.root, self.base / f'copias_{nome}')
                self.assertEqual(saida.getvalue(), '')
                with tarfile.open(arquivo) as pacote:
                    self.assertEqual(len(json.loads(pacote.extractfile(backup.MANIFESTO).read())['avisos']), 1)

    def test_o_pacote_no_stdout_sai_inteiro_com_o_stderr_ausente(self):
        self.manifesto.write_bytes(b'{')
        feito = subprocess.run([sys.executable, '-c', 'import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; import backup; '
                                'backup.ROOT = Path(sys.argv[2]); sys.argv = ["backup", "criar", "--destino", "-"]; sys.stderr = None; '
                                'sys.exit(backup._principal())', str(SCRIPTS), str(self.root)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        self.assertEqual(feito.returncode, 0, feito.stderr)
        with tarfile.open(fileobj=io.BytesIO(feito.stdout)) as pacote:
            self.assertEqual(len(json.loads(pacote.extractfile(backup.MANIFESTO).read())['avisos']), 1)


if __name__ == '__main__':
    unittest.main()
