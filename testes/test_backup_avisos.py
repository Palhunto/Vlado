"""Os avisos do backup são ditos: no stderr do `criar`, no log do agendado e no `verificar`. O que pode impedir a restauração
das contas, e o que espera uma pessoa, vai inteiro; o resto vai pelo tipo e pela quantidade, sem caminho nem id de apuração.
Cada aviso é provocado de verdade. Dados sintéticos; sem rede."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import unittest
from unittest.mock import patch

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
import backup  # noqa: E402
from test_backup_agendado import Base, rclone_falso  # noqa: E402

ITEM, VELHO = 'a' * 32, (1, 1)


class Avisos(Base):
    """``c1`` is the case: it must never be in what is said (the fixture's files live in casos/c1)."""

    def setUp(self):
        super().setUp()
        self.remoto, self.falhas = self.base / 'fora', {}
        patch.object(backup, '_rclone', rclone_falso(self.remoto, self.falhas)).start()
        patch.object(backup, '_avisar', lambda cfg, ok: None).start()
        (self.root / 'acesso/acesso.json').unlink()
        with contextlib.closing(sqlite3.connect(self.root / 'acesso/contas.sqlite')) as banco:
            banco.execute('CREATE TABLE contas (id TEXT, nome TEXT)')
            banco.execute('CREATE INDEX por_nome ON contas (nome)')
            banco.executemany('INSERT INTO contas VALUES (?, ?)', [(f'{n:064}', f'nome {n:060}') for n in range(800)])
            banco.commit()

    # --- one real cause for each warning -------------------------------------------------------
    def renomeacao_interrompida(self):
        caminho = self.root / backup.MANIFESTOS_DO_APAGAMENTO / f'{ITEM}.json'
        caminho.parent.mkdir(parents=True)
        caminho.write_text(json.dumps({'fase': 'renomeando', 'item': {'id': ITEM, 'caso': 'c1'}, 'raizes': []}), encoding='utf-8')
        os.utime(caminho, VELHO)

    def preparo_abandonado(self):
        pasta = self.root / 'casos/c1' / ('.lote_' + 'c1' * 16)  # as comum.pasta_preparacao names it
        pasta.mkdir()
        os.utime(pasta, VELHO)

    def chave_de_fora(self):
        (self.root / 'segredos' / backup.CHAVE_DAS_CONTAS).write_bytes(b'sintetica')

    def json_quebrado(self):
        (self.root / 'casos/c1/quebrado.json').write_text('{', encoding='utf-8')

    def sqlite_quebrado(self):
        (self.root / 'casos/c1/apuracao.sqlite').write_bytes(b'nao e um banco' * 500)

    def banco_corrompido(self):
        caminho = self.root / 'acesso/contas.sqlite'
        dados = bytearray(caminho.read_bytes())
        for pagina in range(3 * 4096, len(dados), 4096):  # the header and the schema stay: it opens, and the content is damaged
            dados[pagina + 8:pagina + 200] = b'\xff' * 192
        caminho.write_bytes(dados)

    @contextlib.contextmanager
    def mudando(self, relativo):
        """The file really grows in the middle of each copy of it (once per copy, or the reading would never end)."""
        alvo, aberto, sha256 = self.root / relativo, open, hashlib.sha256  # the real one: backup.hashlib is this same module

        class Resumo:
            def __init__(resumo):
                resumo.feito, resumo.real = False, sha256()

            def update(resumo, bloco):
                resumo.real.update(bloco)
                if not resumo.feito:
                    resumo.feito = True
                    with aberto(alvo, 'ab') as arquivo:
                        arquivo.write(b' ')

            def hexdigest(resumo):
                return resumo.real.hexdigest()
        copiar = backup._copiar

        def copia(caminho, trabalho):
            with patch.object(backup.hashlib, 'sha256', Resumo) if caminho == alvo else contextlib.nullcontext():
                return copiar(caminho, trabalho)
        with patch.object(backup, '_copiar', copia), patch.object(backup.time, 'sleep', lambda s: None):
            yield

    @contextlib.contextmanager
    def sem_o_diario(self):
        """The accounts store with something still in its log, and SQLite's own copy not available."""
        aberta = sqlite3.connect(self.root / 'acesso/contas.sqlite')
        try:
            aberta.execute('PRAGMA journal_mode=WAL')
            aberta.execute('INSERT INTO contas VALUES (?, ?)', ('novo', 'novo'))
            aberta.commit()
            with patch.object(backup, '_copia_do_banco', return_value=None):
                yield
        finally:
            aberta.close()

    # --- the three places -----------------------------------------------------------------------
    def criar(self):
        erro = io.StringIO()
        with contextlib.redirect_stderr(erro):
            arquivo = backup.criar(self.root, self.base / 'copias')
        return [linha for linha in erro.getvalue().splitlines() if linha], arquivo

    def agendado(self):
        saida, cfg = io.StringIO(), self.configuracao()
        with contextlib.redirect_stdout(saida):
            self.assertTrue(backup._executar_rodada(cfg), 'o aviso não faz o backup falhar')
        return [linha.split('backup: ', 1)[1] for linha in saida.getvalue().splitlines() if 'backup: aviso' in linha], backup._ler_estado(cfg)

    def verificar(self, arquivo):
        return backup.verificar(arquivo, None, self.base / 'trab')['avisos']

    def dito(self, trechos, contexto=contextlib.nullcontext, escondidos=('c1', '.lote_', '.json', ITEM), no_manifesto=1):
        """The same words in the three places, and nothing that names the case in any of them."""
        with contexto():
            linhas, arquivo = self.criar()
        with tarfile.open(arquivo) as pacote:
            completos = json.loads(pacote.extractfile(backup.MANIFESTO).read())['avisos']
        self.assertEqual(len(completos), no_manifesto, completos)
        with contexto():
            log, estado = self.agendado()
        self.assertEqual(len(estado['ultimo']['avisos']), no_manifesto, 'o detalhe fica no estado.json')
        for onde, ditas in (('criar', linhas), ('agendado', log), ('verificar', self.verificar(arquivo))):
            with self.subTest(onde=onde):
                self.assertEqual(len(ditas), 1, ditas)
                for trecho in trechos:
                    self.assertIn(trecho, ditas[0])
                for escondido in escondidos:
                    self.assertNotIn(escondido, ditas[0].replace(backup.MANIFESTO, '').replace('estado.json', ''))
        return completos


class CadaAvisoTest(Avisos):
    def test_sem_aviso_nada_se_diz(self):
        linhas, arquivo = self.criar()
        self.assertEqual((linhas, self.agendado()[0], self.verificar(arquivo)), ([], [], []))

    def test_1_renomeacao_interrompida(self):
        self.renomeacao_interrompida()
        self.assertIn(ITEM, self.dito(['1x apagamento interrompido na renomeação', 'O detalhe está'])[0])

    def test_2_pasta_de_preparo_abandonada(self):
        self.preparo_abandonado()
        self.assertIn('.lote_', self.dito(['1x pasta de preparo abandonada', 'O detalhe está'])[0])

    def test_3_a_chave_das_contas_vai_inteira(self):
        self.chave_de_fora()
        self.dito([f'segredos/{backup.CHAVE_DAS_CONTAS} ficou de fora', 'não abrem depois de restaurar', 'Guarde uma cópia dela'])

    def test_4_arquivo_que_muda_durante_a_leitura(self):
        alvo = 'casos/c1/originais/D001.txt'
        self.assertIn('c1', self.dito(['1x arquivo que mudou durante a leitura'], lambda: self.mudando(alvo), ('c1', 'D001'))[0])

    def test_5_json_que_nao_passa_na_validacao(self):
        self.json_quebrado()
        self.assertIn('quebrado.json', self.dito(['1x arquivo que não passa na própria validação'])[0])

    def test_5_sqlite_de_uma_apuracao_que_nao_passa_na_validacao(self):
        self.sqlite_quebrado()
        self.dito(['1x arquivo que não passa na própria validação'], escondidos=('c1', 'apuracao.sqlite'))

    def test_6_o_banco_das_contas_com_falha_vai_inteiro(self):
        self.banco_corrompido()
        self.dito(['acesso/contas.sqlite: SQLite'], escondidos=('c1',))

    def test_6_a_falha_so_do_quick_check_vai_inteira(self):
        """The index does not agree with the table: SQLite opens and copies it, and only quick_check can tell."""
        caminho = self.root / 'acesso/contas.sqlite'
        with contextlib.closing(sqlite3.connect(caminho)) as banco:
            banco.execute('PRAGMA writable_schema=ON')
            banco.execute("UPDATE sqlite_master SET rootpage = 2 WHERE name = 'por_nome'")
            banco.commit()
        self.dito(['acesso/contas.sqlite: SQLite'], escondidos=('c1',))

    def test_7_o_banco_das_contas_sem_o_diario_vai_inteiro(self):
        self.dito(['acesso/contas.sqlite: copiado sem o diário de escrita', 'podem faltar'], self.sem_o_diario, ('c1',))

    def test_o_banco_das_contas_que_muda_durante_a_leitura_vai_inteiro(self):
        with patch.object(backup, '_copia_do_banco', return_value=None):
            self.dito(['acesso/contas.sqlite: arquivo mudou durante a leitura'], lambda: self.mudando('acesso/contas.sqlite'), ('c1',))

    def test_8_a_retencao_que_falha_e_dita_no_log(self):
        self.falhas['lsjson'] = ''
        with patch.object(backup, '_aplicar_retencao', side_effect=ValueError('rclone falhou: sem permissão para apagar')):
            log, estado = self.agendado()
        self.assertEqual(log, ['aviso: a retenção não foi aplicada: rclone falhou: sem permissão para apagar'])
        self.assertEqual(estado['ultimo']['avisos'], ['rclone falhou: sem permissão para apagar'])

    def test_todos_juntos_cada_tipo_uma_linha_com_a_quantidade(self):
        for causa in (self.renomeacao_interrompida, self.preparo_abandonado, self.chave_de_fora, self.json_quebrado, self.sqlite_quebrado):
            causa()
        (self.root / 'casos/c1/outro.json').write_text('[', encoding='utf-8')
        linhas, arquivo = self.criar()
        self.assertEqual(len(linhas), 4, linhas)
        self.assertIn(backup.CHAVE_DAS_CONTAS, linhas[0])  # the whole ones come first
        self.assertTrue(any('3x arquivo que não passa' in linha for linha in linhas))
        self.assertEqual([linha.removeprefix('Aviso: ') for linha in linhas], self.verificar(arquivo))


class SaidasTest(Avisos):
    def comando(self, *argumentos, antes=''):
        return subprocess.run([sys.executable, '-c', f'import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; import backup; '
                               f'backup.ROOT = Path(sys.argv[2]); sys.argv = ["backup", *sys.argv[3:]]; {antes} sys.exit(backup._principal())',
                               str(TESTES.parent / 'scripts'), str(self.root), *argumentos], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=120, env={**os.environ, 'PYTHONIOENCODING': 'utf-8',
                                                'VLADO_BACKUP_TRABALHO': str(self.base / 'trabalho_cmd')})

    def causas(self):
        for causa in (self.renomeacao_interrompida, self.preparo_abandonado, self.chave_de_fora, self.json_quebrado, self.banco_corrompido):
            causa()

    def test_o_pacote_no_stdout_sai_inteiro_com_os_avisos_no_stderr_ou_sem_stderr(self):
        self.causas()
        for antes in ('', 'sys.stderr = None;'):
            with self.subTest(antes=antes):
                feito = self.comando('criar', '--destino', '-', antes=antes)
                erro = feito.stderr.decode('utf-8')
                self.assertEqual(feito.returncode, 0, erro)
                with tarfile.open(fileobj=io.BytesIO(feito.stdout)) as pacote:
                    self.assertEqual(len(json.loads(pacote.extractfile(backup.MANIFESTO).read())['avisos']), 5)
                self.assertEqual(erro.count('Aviso: '), 0 if antes else 5, erro)
                self.assertNotIn('casos/c1', erro)

    def test_o_codigo_de_saida_nao_muda_com_aviso(self):
        self.causas()
        feito = self.comando('criar', '--destino', str(self.base / 'copias_cmd'))
        self.assertEqual(feito.returncode, 0, feito.stderr)
        arquivo = next((self.base / 'copias_cmd').iterdir())
        feito = self.comando('verificar', str(arquivo))
        self.assertEqual(feito.returncode, 0, feito.stderr)
        resumo = json.loads(feito.stdout.decode('utf-8'))
        self.assertTrue(resumo['hashes_conferidos'])
        self.assertEqual(len(resumo['avisos']), 5)
        self.assertNotIn('casos/c1', json.dumps(resumo))


class TextoTest(unittest.TestCase):
    """`verificar` lê pacote de qualquer versão, e o que está escrito nele é dado: só sai inteiro o que é exatamente um dos textos."""

    def test_o_que_nao_e_exatamente_um_dos_textos_so_se_conta(self):
        for aviso in ('casos/c1/x: coisa nova', f'apagamento em conflito: item {ITEM} (caso, apuração c1): o ORIGINAL de casos/c1 ficou',
                      f'apagamento em conflito: item {ITEM} (caso, apuração conhecida): o ORIGINAL de casos/c1 ficou de fora',
                      'acesso/contas.sqlite: SQLite com falha no quick_check\ncasos/c1', 'acesso/contas.sqlite: \x1b[31mc1', 'c1' * 9999,
                      f'segredos/{backup.CHAVE_DAS_CONTAS} ficou de fora, com os segredos: \x1b]0;c1', 3, None, ['c1'], {'c1': 1}):
            with self.subTest(aviso=repr(aviso)[:60]):
                self.assertEqual(backup.linhas_dos_avisos([aviso], 'ali'), ['1x aviso de outro tipo. O detalhe está ali.'])

    def test_avisos_que_nao_sao_lista(self):
        for avisos in (None, 'texto', {}, 3):
            self.assertEqual(backup.linhas_dos_avisos(avisos, 'ali'), [])

    def test_todo_texto_de_quem_espera_sai_inteiro(self):
        for apuracao in ('conhecida', 'desconhecida'):
            for aviso in (
                    f'apagamento em conflito: item {ITEM} (caso, apuração {apuracao}): o ORIGINAL de 2 parte(s) do item ficou de fora',
                    f'apagamento que espera uma pessoa: o manifesto do item {ITEM} (apuração {apuracao}) não se lê ou não se reconhece (OSError)',
                    f'apagamento que espera uma pessoa: 1 parte(s) do item {ITEM} (apuração {apuracao}) não está(ão) no lugar',
                    f'apagamento que espera uma pessoa: a quarentena casos/.apagando/{ITEM} (apuração {apuracao}) não tem manifesto',
                    'a pasta lixeira/.apagando não se lista (PermissionError): não se sabe'):
                self.assertEqual(backup.linhas_dos_avisos([aviso], 'ali'), [f'{aviso}.'])


if __name__ == '__main__':
    unittest.main()
