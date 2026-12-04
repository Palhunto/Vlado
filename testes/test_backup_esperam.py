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


class SubstituirTest(Cenario):
    """R1 da Coruja na 6d0a0a9: ``restaurar --substituir`` troca o conteúdo das pastas, a quarentena incluída, e nenhum
    backup tem o que está nela. Com um conflito aberto o operador lia só "Restaurado" e o original guardado sumia (40
    arquivos, na cena dela). Agora a restauração recusa com a lista do que se perderia, antes de escrever qualquer coisa;
    ``--descartar-quarentena`` restaura assim mesmo e diz o que descartou."""

    ARQUIVOS = 40

    def setUp(self):
        super().setUp()
        (self.root / 'lixeira/registro.json').write_text(json.dumps({'itens': [{'id': ITEM, 'caso': 'alpha'}]}), encoding='utf-8')

    def original_na_quarentena(self, destino=None, quantos=None):
        pasta = self.root / (destino or self.destino)
        (pasta / 'originais').mkdir(parents=True)
        for numero in range(quantos or self.ARQUIVOS):
            (pasta / 'originais' / f'pagina_{numero:03}.md').write_text(f'Original sintético {numero}.\n', encoding='utf-8')
        return pasta

    def conflito(self):
        """The original of the case only in the quarantine, and something recreated in its place."""
        (self.root / 'casos/alpha').rename(self.root / 'casos/de_lado')
        self.original_na_quarentena()
        (self.root / 'casos/de_lado').rename(self.root / 'casos/alpha')
        self.gravar(backup.FASE_CONFLITO)

    def pacote(self):
        with contextlib.redirect_stderr(io.StringIO()):
            return backup.criar(self.root, self.base / 'copias')

    def retrato(self):
        return {caminho.relative_to(self.root).as_posix(): caminho.read_bytes() if caminho.is_file() else None
                for caminho in sorted(self.root.rglob('*'))}

    def restaurar(self, arquivo, **opcoes):
        """(what was restored or the refusal, what the operator reads in stderr)."""
        erro = io.StringIO()
        with contextlib.redirect_stderr(erro):
            try:
                return backup.restaurar(self.root, arquivo, substituir=True, **opcoes), erro.getvalue()
            except ValueError as recusa:
                return recusa, erro.getvalue()

    def test_com_conflito_aberto_recusa_com_a_lista_e_nada_muda(self):
        self.conflito()
        arquivo, antes = self.pacote(), self.retrato()
        recusa, erro = self.restaurar(arquivo)
        self.assertIsInstance(recusa, ValueError)
        linhas = str(recusa).split('\n')
        self.assertEqual((linhas[0], linhas[-1]), (backup.SUBSTITUIR_PERDERIA, backup.SUBSTITUIR_COMO_SEGUIR))
        self.assertEqual(len(linhas), 3, linhas)
        for trecho in (f'item {ITEM}', 'caso, apuração conhecida', 'apagamento em conflito', 'o original de 1 parte(s) está só na quarentena',
                       f'{self.ARQUIVOS} arquivo(s)'):
            self.assertIn(trecho, linhas[1])
        self.assertNotIn('alpha', str(recusa))  # the id and whether the case is known, never which
        self.assertIn('--descartar-quarentena', linhas[-1])
        self.assertIn('Nada foi restaurado', linhas[0])
        self.assertEqual(erro, '')
        self.assertEqual(self.retrato(), antes)  # nothing written, nothing moved: not even a staging folder

    def test_com_a_opcao_explicita_restaura_e_diz_o_que_descartou(self):
        self.conflito()
        arquivo = self.pacote()
        guardados = [p for p in (self.root / self.destino).rglob('*') if p.is_file()]
        self.assertEqual(len(guardados), self.ARQUIVOS)
        feito, erro = self.restaurar(arquivo, descartar_quarentena=True)
        self.assertEqual(sorted(feito), ['casos', 'conversas', 'execucoes', 'lixeira'])
        self.assertFalse((self.root / 'casos/.apagando').exists())
        self.assertFalse(self.manifesto.exists())
        self.assertEqual(erro.count('Aviso: descartado com a quarentena do destino: '), 1, erro)
        for trecho in (ITEM, 'apagamento em conflito', f'{self.ARQUIVOS} arquivo(s)'):
            self.assertIn(trecho, erro)
        self.assertNotIn('alpha', erro)
        self.assertEqual((self.root / 'casos/alpha/doc.txt').read_text(encoding='utf-8'), 'sintético')
        self.assertEqual(self.restaurar(arquivo), (feito, ''))  # with nothing kept there any more, as before

    def test_cada_coisa_que_nenhum_backup_tem_recusa_e_a_que_foi_confirmada_nao(self):
        outro = f'casos/.apagando/{OUTRO}/0'
        casos = {
            'interrompido antes de confirmado': (lambda: (self.gravar(backup.FASE_RENOMEANDO), self.original_na_quarentena(quantos=3)),
                                                 [f'item {ITEM} (apuração conhecida): apagamento interrompido antes de confirmado; 1 parte(s) '
                                                  'na quarentena, que a próxima partida da Mesa devolve ao lugar (3 arquivo(s))']),
            'manifesto que não se lê': (lambda: (self.manifesto.write_bytes(b'{'), self.original_na_quarentena(quantos=2)),
                                        [f'item {ITEM} (apuração conhecida): manifesto que não se lê ou não se reconhece; não se sabe em '
                                         'que ponto o apagamento parou, e a quarentena dele guarda 2 arquivo(s)']),
            'manifesto que não se lê, sem nada na quarentena': (lambda: self.manifesto.write_bytes(b'{'),
                                                                [f'item {ITEM} (apuração conhecida): manifesto que não se lê ou não se '
                                                                 'reconhece; não se sabe em que ponto o apagamento parou, e a quarentena '
                                                                 'dele guarda 0 arquivo(s)']),
            'parte em lugar nenhum': (lambda: self.gravar(backup.FASE_RENOMEANDO, raizes=[['casos/sumida', self.destino]]),
                                      [f'item {ITEM} (apuração conhecida): 1 parte(s) fora do lugar e fora da quarentena; um volume pode '
                                       'não estar montado, e o manifesto é o único mapa delas']),
            'quarentena sem manifesto': (lambda: self.original_na_quarentena(outro, quantos=5),
                                         [f'quarentena casos/.apagando/{OUTRO} (apuração desconhecida) sem manifesto: pode ser o original '
                                          'de um item (5 arquivo(s))']),
            'conflito e quarentena sem manifesto': (lambda: (self.conflito(), self.original_na_quarentena(f'execucoes/.apagando/{OUTRO}/0', 1)),
                                                    [f'item {ITEM} (caso, apuração conhecida): apagamento em conflito; o original de 1 parte(s) '
                                                     f'está só na quarentena ({self.ARQUIVOS} arquivo(s))',
                                                     f'quarentena execucoes/.apagando/{OUTRO} (apuração desconhecida) sem manifesto: pode ser '
                                                     'o original de um item (1 arquivo(s))']),
            # Confirmed: what it set aside was to be deleted. And what holds nothing.
            'apagamento confirmado': (lambda: (self.gravar(backup.FASE_REMOVENDO), self.original_na_quarentena()), []),
            'renomeando sem nada na quarentena': (lambda: self.gravar(backup.FASE_RENOMEANDO), []),
            'quarentena vazia': (lambda: (self.root / 'casos/.apagando' / OUTRO).mkdir(parents=True), []),
            'nada': (lambda: None, []),
        }
        for nome, (montar, esperado) in casos.items():
            with self.subTest(nome=nome):
                self.doCleanups()
                self.setUp()
                arquivo = self.pacote()  # before: the backup itself waits for a deletion interrupted a moment ago
                montar()
                self.assertEqual(backup._perdas_ao_substituir(self.root, backup.PASTAS), esperado)
                antes = self.retrato()
                feito, _ = self.restaurar(arquivo)
                if esperado:
                    self.assertEqual(str(feito).split('\n')[1:-1], [f'  - {linha}' for linha in esperado])
                    self.assertEqual(self.retrato(), antes)
                else:
                    self.assertEqual(sorted(feito), ['casos', 'conversas', 'execucoes', 'lixeira'])
                    self.assertFalse((self.root / 'casos/.apagando').exists())

    def test_a_pasta_que_nao_se_lista_tambem_recusa(self):
        self.original_na_quarentena(f'casos/.apagando/{OUTRO}/0', 1)
        arquivo, scandir, antes = self.pacote(), os.scandir, self.retrato()

        def negado(caminho='.'):
            if Path(caminho) == self.root / 'casos/.apagando':
                raise PermissionError(13, 'Permission denied')
            return scandir(caminho)
        with mock.patch.object(backup.os, 'scandir', negado):
            self.assertEqual(backup._perdas_ao_substituir(self.root, backup.PASTAS),
                             ['a pasta casos/.apagando não se lista (PermissionError): não dá para saber o que a quarentena guarda'])
            with self.assertRaises(ValueError) as recusa:
                backup.restaurar(self.root, arquivo, substituir=True)
        self.assertIn('casos/.apagando não se lista', str(recusa.exception))
        self.assertEqual(self.retrato(), antes)

        def sem_os_manifestos(caminho='.'):
            if Path(caminho) == self.root / backup.MANIFESTOS_DO_APAGAMENTO:
                raise PermissionError(13, 'Permission denied')
            return scandir(caminho)
        with mock.patch.object(backup.os, 'scandir', sem_os_manifestos):
            for pastas in (backup.PASTAS, ('casos',), ('lixeira',)):  # an older package may lack the trash: it refuses all the same
                self.assertEqual(backup._perdas_ao_substituir(self.root, pastas),
                                 ['a pasta lixeira/.apagando não se lista (PermissionError): não dá para saber o que a quarentena guarda'])
            self.assertEqual(backup._perdas_ao_substituir(self.root, ('acesso', 'ajustes')), [])

    def test_so_conta_a_quarentena_das_pastas_que_a_restauracao_troca(self):
        self.original_na_quarentena(f'conversas/.apagando/{OUTRO}/0', 1)
        self.assertEqual(len(backup._perdas_ao_substituir(self.root, backup.PASTAS)), 1)
        self.assertEqual(backup._perdas_ao_substituir(self.root, ('casos', 'acesso')), [])  # conversas stays as it is
        self.assertEqual(backup._perdas_ao_substituir(self.root, ('acesso', 'ajustes', 'entrada')), [])
        self.conflito()  # the manifest is the map, the roots are the content: any of the four folders takes part of it
        for pastas in (('casos',), ('lixeira',), ('execucoes',)):
            self.assertEqual(len(backup._perdas_ao_substituir(self.root, pastas)), 1, pastas)
        self.assertEqual(backup._perdas_ao_substituir(self.root, ('acesso',)), [])

    def test_o_que_nao_deu_para_contar_recusa_do_mesmo_jeito(self):
        self.conflito()
        with mock.patch.object(backup, '_arquivos_em', side_effect=PermissionError(13, 'Permission denied')):
            perdas = backup._perdas_ao_substituir(self.root, backup.PASTAS)
        self.assertEqual(len(perdas), 1)
        self.assertIn('arquivos que não deu para contar', perdas[0])

    def test_um_link_na_quarentena_conta_como_um_e_nao_e_seguido(self):
        fora = self.base / 'fora'
        fora.mkdir()
        for numero in range(7):
            (fora / f'{numero}.txt').write_text('fora das pastas de dados', encoding='utf-8')
        pasta = self.original_na_quarentena(f'casos/.apagando/{OUTRO}/0', 2)
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(fora), str(pasta / 'atalho'))
        else:
            os.symlink(fora, pasta / 'atalho')
        self.addCleanup(lambda: os.path.lexists(pasta / 'atalho') and (os.rmdir(pasta / 'atalho') if os.name == 'nt'
                                                                       else os.unlink(pasta / 'atalho')))
        self.assertEqual(backup._arquivos_em(self.root / 'casos/.apagando' / OUTRO), 3)

    def test_o_guia_diz_a_recusa_e_a_opcao_e_a_secao_que_a_recusa_cita_existe(self):
        guia = (SCRIPTS.parent / 'deploy/BACKUP.md').read_text(encoding='utf-8')
        self.assertIn('deploy/BACKUP.md, seção "Quarentena do apagamento"', backup.SUBSTITUIR_COMO_SEGUIR)
        self.assertIn('\n### Quarentena do apagamento', guia)
        for trecho in ('**Por isso ela se recusa**', '--substituir --descartar-quarentena', 'A\nrecusa vem antes de qualquer escrita'):
            self.assertIn(trecho, guia)
        self.assertIn('--descartar-quarentena', (SCRIPTS.parent / 'deploy/INCIDENTE.md').read_text(encoding='utf-8'))

    def test_pela_linha_de_comando_recusa_com_saida_1_e_a_opcao_passa(self):
        self.conflito()
        arquivo = self.pacote()
        ambiente = {**os.environ, 'VLADO_BACKUP_RAIZ': str(self.root), 'VLADO_BACKUP_TRABALHO': str(self.base / 'trabalho'),
                    'VLADO_AMBIENTE': '', 'PYTHONUTF8': '1'}

        def comando(*opcoes):
            return subprocess.run([sys.executable, str(SCRIPTS / 'backup.py'), 'restaurar', str(arquivo), '--substituir',
                                   '--mesmo-com-a-mesa-no-ar', *opcoes], env=ambiente, capture_output=True, text=True,
                                  encoding='utf-8', timeout=180)
        feito = comando()
        self.assertEqual(feito.returncode, 1, feito.stderr)
        self.assertTrue(feito.stderr.startswith(f'Erro: {backup.SUBSTITUIR_PERDERIA}\n  - item {ITEM} '), feito.stderr)
        self.assertIn('--descartar-quarentena', feito.stderr)
        self.assertNotIn('Restaurado', feito.stderr)
        self.assertEqual(len([p for p in (self.root / self.destino).rglob('*') if p.is_file()]), self.ARQUIVOS)
        feito = comando('--descartar-quarentena')
        self.assertEqual(feito.returncode, 0, feito.stderr)
        self.assertIn('Aviso: descartado com a quarentena do destino: item ' + ITEM, feito.stderr)
        self.assertIn('Restaurado: casos, conversas, execucoes, lixeira', feito.stderr)
        self.assertFalse((self.root / 'casos/.apagando').exists())


if __name__ == '__main__':
    unittest.main()
