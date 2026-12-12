"""Núcleo do livro de registros (P66, commit 2): formato, duas fases, trava, cache por sha256 e conferência contra o disco.

Usa um mecanismo de mentira («falso») cujos registros são pastas de eventos em casos/alpha/quadros/falso/<id>/NNNNNNNN_x.json.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import livro_registros as livro  # noqa: E402

CASO = 'alpha'


def _id():
    return 'F' + uuid.uuid4().hex


def _devolver(guardados):
    """Devolve o registro de mecanismos que o teste trocou (o «origens» de verdade, commit 4, fica para os outros testes do mesmo processo)."""
    livro._MECANISMOS.clear()
    livro._MECANISMOS.update(guardados[0])
    livro._LEITORES.clear()
    livro._LEITORES.update(guardados[1])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        livro.esquecer_cache()
        self.addCleanup(livro.esquecer_cache)
        self.addCleanup(_devolver, (dict(livro._MECANISMOS), dict(livro._LEITORES)))
        livro._MECANISMOS.clear()  # só o de mentira: o núcleo se testa sem o «origens» de verdade, que se registra ao ser importado
        livro._LEITORES.clear()
        livro.registrar_mecanismo('falso', self.pastas)
        self.base = self.root / 'casos' / CASO / 'quadros' / 'falso'
        (self.root / 'casos' / CASO).mkdir(parents=True)

    def pastas(self, root, caso):
        return {p.name: p for p in sorted(self.base.glob('F*'))} if self.base.is_dir() else {}

    def arquivo(self, registro, sequencia):
        return self.base / registro / f'{sequencia:08d}_{"a" * 32}.json'

    def conteudo(self, valor):
        return json.dumps({'valor': valor}, sort_keys=True).encode('utf-8')

    def gravar(self, registro, sequencia, valor):
        """Grava um evento como o produto vai gravar: intenção (com o hash do evento anterior, como quem grava o leu), rename, confirmação."""
        dados = self.conteudo(valor)
        destino = self.arquivo(registro, sequencia)
        anterior = self.arquivo(registro, sequencia - 1)
        anterior = hashlib.sha256(anterior.read_bytes()).hexdigest() if sequencia > 1 and anterior.exists() else None
        with livro.gravacao(self.root, CASO, 'falso', registro, sequencia, hashlib.sha256(dados).hexdigest(), destino, anterior=anterior):
            destino.parent.mkdir(parents=True, exist_ok=True)
            temporario = destino.with_suffix('.tmp')  # o evento entra por rename, como no produto: ninguém o vê pela metade
            temporario.write_bytes(dados)
            os.replace(temporario, destino)
        return destino

    def problemas(self, **opcoes):
        return [(p['problema'], p['gravidade']) for p in livro.conferir(self.root, CASO, **opcoes)]

    def caminho(self):
        return self.root / 'casos' / CASO / livro.PASTA / livro.NOME

    def linhas(self):
        return [json.loads(l) for l in self.caminho().read_bytes().split(b'\n') if l]


class FormatoETest(Base):
    def test_uma_gravacao_vira_intencao_e_confirmacao_encadeadas_e_so_com_hash_sequencia_colecao_e_id(self):
        r = _id()
        self.gravar(r, 1, 'x')
        a, b = self.linhas()
        self.assertEqual((a['n'], a['tipo'], a['a'], a['c'], a['r'], a['s']), (1, 'intencao', None, 'falso', r, 1))
        self.assertEqual(a['h'], hashlib.sha256(self.conteudo('x')).hexdigest())
        self.assertEqual((b['n'], b['tipo'], b['de']), (2, 'confirmacao', 1))
        self.assertEqual(b['a'], hashlib.sha256(self.caminho().read_bytes().split(b'\n')[0]).hexdigest())
        self.assertEqual(set(a), {'n', 'tipo', 'em', 'a', 'c', 'r', 's', 'h'}, 'nenhum nome, conteúdo, documento ou marca de proteção')
        self.assertEqual(set(b), {'n', 'tipo', 'em', 'a', 'de'})
        self.assertEqual(livro.ponta(self.root, CASO), {'linhas': 2, 'hash': hashlib.sha256(self.caminho().read_bytes().split(b'\n')[1]).hexdigest()})
        self.assertEqual(self.problemas(), [])

    def test_a_linha_fora_do_formato_ou_da_ordem_e_recusada(self):
        r = _id()
        self.gravar(r, 1, 'x')
        for tipo, campos in [('invento', {}), ('intencao', {'c': 'falso', 'r': r, 's': 3, 'h': '0' * 64}),
                             ('intencao', {'c': 'falso', 'r': r, 's': 2, 'h': 'x'}), ('confirmacao', {'de': 1}),
                             ('abandono', {'de': 99, 'por': 'operador'}), ('intencao', {'c': 'falso', 'r': r, 's': 2, 'h': '0' * 64, 'nome': 'Fulano'})]:
            with self.subTest(tipo=tipo, campos=campos), self.assertRaises(ValueError):
                livro.acrescentar(self.root, CASO, tipo, **campos)
        self.assertEqual(len(self.linhas()), 2)

    def test_dois_eventos_no_mesmo_registro_seguem_a_sequencia(self):
        r = _id()
        self.gravar(r, 1, 'x')
        self.gravar(r, 2, 'y')
        self.assertEqual(self.problemas(), [])
        self.assertEqual([l['s'] for l in self.linhas() if l['tipo'] == 'intencao'], [1, 2])


class AdulteracaoDoDiscoTest(Base):
    def setUp(self):
        super().setUp()
        self.r = _id()
        self.gravar(self.r, 1, 'um')
        self.gravar(self.r, 2, 'dois')

    def test_troca_do_ultimo_evento_por_valor_valido(self):
        self.arquivo(self.r, 2).write_bytes(self.conteudo('forjado'))
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')])

    def test_troca_do_unico_evento_por_valor_valido(self):
        outro = _id()
        self.gravar(outro, 1, 'sozinho')
        self.arquivo(outro, 1).write_bytes(self.conteudo('forjado'))
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')])

    def test_truncar_retira_o_ultimo_evento(self):
        self.arquivo(self.r, 2).unlink()
        self.assertEqual(self.problemas(), [('evento_retirado', 'adulteracao')])

    def test_pasta_do_registro_apagada(self):
        import shutil
        shutil.rmtree(self.base / self.r)
        self.assertEqual(self.problemas(), [('registro_ausente', 'adulteracao')])

    def test_evento_acrescentado_por_fora_nao_tem_linha(self):
        self.arquivo(self.r, 3).write_bytes(self.conteudo('de fora'))
        self.assertEqual(self.problemas(), [('evento_sem_linha', 'adulteracao')])

    def test_registro_inteiro_criado_por_fora_nao_tem_linha(self):
        (self.base / _id()).mkdir()
        self.assertEqual(self.problemas(), [], 'pasta vazia não é registro')
        novo = self.base / _id()
        novo.mkdir()
        (novo / ('0' * 7 + '1_' + 'b' * 32 + '.json')).write_bytes(self.conteudo('de fora'))
        self.assertEqual(self.problemas(), [('registro_sem_linha', 'adulteracao')])

    def test_a_troca_do_primeiro_de_dois_eventos_e_da_cadeia_do_historico_nao_do_livro(self):
        self.arquivo(self.r, 1).write_bytes(self.conteudo('forjado'))
        # o livro guarda o último evento de cada registro; o primeiro, de dois, é da cadeia do próprio histórico (hash dos bytes do anterior)
        self.assertEqual(self.problemas(), [])


class QuedaTest(Base):
    def test_intencao_sem_evento_e_queda_antes_do_rename_e_a_pendencia_se_encerra_como_abandono(self):
        r = _id()
        n = livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=r, s=1, h=hashlib.sha256(self.conteudo('x')).hexdigest())
        self.assertEqual(self.problemas(), [('pendente', 'pendencia')])
        self.assertEqual(livro.pendencias(self.root, CASO)[0]['n'], n)
        self.assertEqual(livro.encerrar_pendencia(self.root, CASO, n, self.arquivo(r, 1), por='partida', abandonar=False), 'pendente')
        self.assertEqual(livro.encerrar_pendencia(self.root, CASO, n, self.arquivo(r, 1), por='partida'), 'abandonada')
        self.assertEqual(self.problemas(), [])
        self.assertEqual(livro._carregar(self.caminho())[0].abandonos[0]['por'], 'partida', 'o abandono fica registrado e visível')

    def test_intencao_com_evento_que_bate_e_queda_depois_do_rename_e_a_pendencia_se_encerra_como_confirmacao(self):
        r = _id()
        dados = self.conteudo('x')
        n = livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=r, s=1, h=hashlib.sha256(dados).hexdigest())
        self.arquivo(r, 1).parent.mkdir(parents=True)
        self.arquivo(r, 1).write_bytes(dados)
        self.assertEqual(self.problemas(), [('pendente', 'pendencia')])
        self.assertEqual(livro.encerrar_pendencia(self.root, CASO, n, self.arquivo(r, 1), por='partida'), 'confirmada')
        self.assertEqual(self.problemas(), [])

    def test_intencao_com_outro_evento_no_lugar_e_adulteracao_e_nada_a_encerra(self):
        r = _id()
        n = livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=r, s=1, h=hashlib.sha256(self.conteudo('x')).hexdigest())
        self.arquivo(r, 1).parent.mkdir(parents=True)
        self.arquivo(r, 1).write_bytes(self.conteudo('outro'))
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')])
        with self.assertRaises(ValueError):
            livro.encerrar_pendencia(self.root, CASO, n, self.arquivo(r, 1), por='partida')

    def test_evento_sumido_com_confirmacao_e_adulteracao_nao_queda(self):
        r = _id()
        self.gravar(r, 1, 'x')
        self.arquivo(r, 1).unlink()
        self.assertEqual(self.problemas(), [('registro_ausente', 'adulteracao')])

    def test_falha_no_bloco_antes_do_rename_vira_abandono_da_gravacao(self):
        r = _id()
        with self.assertRaises(RuntimeError), livro.gravacao(self.root, CASO, 'falso', r, 1, '1' * 64, self.arquivo(r, 1), anterior=None):
            raise RuntimeError('disco cheio')
        self.assertEqual(self.problemas(), [])
        self.assertEqual([(a['por'], a['s']) for a in livro._carregar(self.caminho())[0].abandonos], [('gravacao', 1)])

    def test_falha_no_bloco_depois_do_rename_vira_confirmacao(self):
        r = _id()
        dados = self.conteudo('x')
        with self.assertRaises(RuntimeError), livro.gravacao(self.root, CASO, 'falso', r, 1, hashlib.sha256(dados).hexdigest(), self.arquivo(r, 1),
                                                             anterior=None):
            self.arquivo(r, 1).parent.mkdir(parents=True)
            self.arquivo(r, 1).write_bytes(dados)
            raise RuntimeError('falhou depois')
        self.assertEqual(self.problemas(), [])

    def test_o_registro_com_pendencia_nao_aceita_nova_intencao_ate_encerrar(self):
        r = _id()
        n = livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=r, s=1, h='2' * 64)
        with self.assertRaisesRegex(ValueError, 'pendente'):
            livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=r, s=1, h='3' * 64)
        livro.acrescentar(self.root, CASO, 'abandono', de=n, por='pessoa')
        livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=r, s=1, h='3' * 64)

    def test_cauda_sem_quebra_de_linha_nao_conta_e_a_proxima_gravacao_a_descarta(self):
        r = _id()
        self.gravar(r, 1, 'x')
        with open(self.caminho(), 'ab') as f:
            f.write(b'{"n":3,"tipo":"inten')
        livro.esquecer_cache()
        self.assertEqual(self.problemas(), [])
        self.assertEqual(livro.ponta(self.root, CASO)['linhas'], 2)
        self.gravar(r, 2, 'y')
        self.assertEqual(len(self.linhas()), 4)
        livro.esquecer_cache()
        self.assertEqual(self.problemas(), [])


class AdulteracaoDoLivroTest(Base):
    def setUp(self):
        super().setUp()
        for _ in range(3):
            self.gravar(_id(), 1, 'x')

    def test_linha_do_meio_trocada_quebra_a_cadeia_e_o_livro_recusa_gravar(self):
        dados = self.caminho().read_bytes().replace(b'"s":1', b'"s":7', 1)
        self.caminho().write_bytes(dados)
        livro.esquecer_cache()
        self.assertIn(('livro_quebrado', 'adulteracao'), self.problemas())
        with self.assertRaisesRegex(ValueError, 'não confere'):
            self.gravar(_id(), 1, 'y')

    def test_linha_apagada_do_meio_quebra_a_cadeia(self):
        linhas = self.caminho().read_bytes().split(b'\n')
        del linhas[2]
        self.caminho().write_bytes(b'\n'.join(linhas))
        livro.esquecer_cache()
        self.assertIn(('livro_quebrado', 'adulteracao'), self.problemas())

    def test_limite_dito_o_fim_do_livro_cortado_junto_com_o_ultimo_registro_nao_se_percebe(self):
        """O limite que o PDF declara: a cadeia não guarda o que veio depois do último elo."""
        ultimo = _id()
        self.gravar(ultimo, 1, 'ultimo')
        linhas = self.caminho().read_bytes().split(b'\n')
        self.caminho().write_bytes(b'\n'.join(linhas[:-3]) + b'\n')  # tira intenção e confirmação do último
        import shutil
        shutil.rmtree(self.base / ultimo)
        livro.esquecer_cache()
        self.assertEqual(self.problemas(), [])

    def test_limite_dito_o_livro_refeito_com_a_cadeia_recalculada_nao_se_percebe_de_outro_processo(self):
        """O segundo limite que o PDF declara: quem tem o disco e recalcula o campo ``a`` de todas as linhas deixa um livro consistente. É «reescrito», não só «cortado»."""
        linhas = [json.loads(l) for l in self.caminho().read_bytes().split(b'\n') if l]
        linhas[0]['em'] = '2026-11-29T13:00:00'
        anterior, saida = None, []
        for linha in linhas:
            linha['a'] = anterior
            bruto = livro._serializar(linha)
            anterior = hashlib.sha256(bruto).hexdigest()
            saida.append(bruto)
        self.caminho().write_bytes(b'\n'.join(saida) + b'\n')
        livro.esquecer_cache()
        self.assertEqual(self.problemas(), [])

    def test_troca_com_mesmo_tamanho_e_mesmo_mtime_nao_engana_dentro_do_processo(self):
        self.assertEqual(self.problemas(), [])  # o processo leu e guardou
        antes = os.stat(self.caminho())
        dados = self.caminho().read_bytes()
        trocado = dados.replace(b'"s":1', b'"s":2', 1)
        self.assertEqual(len(trocado), len(dados))
        self.caminho().write_bytes(trocado)
        os.utime(self.caminho(), ns=(antes.st_atime_ns, antes.st_mtime_ns))
        depois = os.stat(self.caminho())
        self.assertEqual((depois.st_size, depois.st_mtime_ns), (antes.st_size, antes.st_mtime_ns))
        self.assertIn(('livro_reescrito', 'adulteracao'), self.problemas())
        with self.assertRaises(ValueError):
            self.gravar(_id(), 1, 'y')

    def test_quem_grava_sem_ter_lido_nao_apaga_a_prova_a_proxima_leitura_ainda_acusa(self):
        """O gravador só olha o stat (O(1)): troca com o mesmo tamanho e mtime não o impede de gravar, mas a leitura seguinte acusa, sempre."""
        self.assertEqual(self.problemas(), [])
        antes = os.stat(self.caminho())
        dados = self.caminho().read_bytes()
        self.caminho().write_bytes(dados.replace(b'"s":1', b'"s":2', 1))
        os.utime(self.caminho(), ns=(antes.st_atime_ns, antes.st_mtime_ns))
        self.gravar(_id(), 1, 'y')
        self.assertIn(('livro_reescrito', 'adulteracao'), self.problemas())
        with self.assertRaises(ValueError):
            self.gravar(_id(), 1, 'z')

    def test_livro_restaurado_ao_que_era_volta_a_conferir(self):
        original = self.caminho().read_bytes()
        self.problemas()
        self.caminho().write_bytes(original.replace(b'"s":1', b'"s":2', 1))
        self.assertIn(('livro_reescrito', 'adulteracao'), self.problemas())
        self.caminho().write_bytes(original)
        self.assertEqual(self.problemas(), [])

    def test_a_verificacao_sem_cache_refaz_a_cadeia_inteira(self):
        self.assertEqual(livro.verificar(self.root, CASO)['problemas'], [])
        self.caminho().write_bytes(self.caminho().read_bytes().replace(b'"s":1', b'"s":9', 1))
        achado = livro.verificar(self.root, CASO)
        self.assertTrue(any(p['problema'] == 'livro_quebrado' for p in achado['problemas']))


class ConcorrenciaTest(Base):
    def test_threads_gravando_juntas_mantem_a_cadeia(self):
        def trabalho():
            for _ in range(15):
                self.gravar(_id(), 1, 'x')
        fios = [threading.Thread(target=trabalho) for _ in range(4)]
        for fio in fios:
            fio.start()
        for fio in fios:
            fio.join()
        achado = livro.verificar(self.root, CASO)
        self.assertEqual((achado['linhas'], achado['problemas']), (4 * 15 * 2, []))

    def test_dois_processos_gravando_juntos_mantem_a_cadeia_e_o_leitor_continua_de_onde_parou(self):
        self.gravar(_id(), 1, 'primeiro')
        self.assertEqual(self.problemas(), [])  # este processo guarda a cadeia
        codigo = (
            'import sys, uuid\n'
            f'sys.path.insert(0, {str(SCRIPTS)!r})\n'
            'import livro_registros as L\n'
            "L.registrar_mecanismo('falso', lambda root, caso: {})\n"
            'from pathlib import Path\n'
            f'root = Path({str(self.root)!r})\n'
            'for _ in range(20):\n'
            "    r = 'F' + uuid.uuid4().hex\n"
            "    n = L.acrescentar(root, 'alpha', 'intencao', c='falso', r=r, s=1, h='4' * 64)\n"
            "    L.acrescentar(root, 'alpha', 'abandono', de=n, por='operador')\n")
        processos = [subprocess.Popen([sys.executable, '-I', '-c', codigo]) for _ in range(2)]
        for p in processos:
            self.assertEqual(p.wait(timeout=120), 0)
        livro_lido, reescrito = livro._carregar(self.caminho())
        self.assertFalse(reescrito, 'linhas a mais no fim são continuação, não reescrita')
        self.assertEqual(livro_lido.proxima - 1, 2 + 2 * 2 * 20)
        achado = livro.verificar(self.root, CASO)
        self.assertEqual((achado['linhas'], [p for p in achado['problemas'] if p['gravidade'] == 'adulteracao']), (2 + 80, []))


class CaminhoQuenteTest(Base):
    """A leitura de cada mecanismo já abriu o último evento: confere com o livro sem abrir arquivo nenhum."""

    def setUp(self):
        super().setUp()
        self.r = _id()
        self.gravar(self.r, 1, 'um')
        self.gravar(self.r, 2, 'dois')
        self.h2 = hashlib.sha256(self.conteudo('dois')).hexdigest()

    def quente(self, eventos, sha, registro=None):
        return [(p['problema']) for p in livro.conferir_registro(self.root, CASO, 'falso', registro or self.r, eventos, sha)]

    def test_confere_sem_abrir_arquivo(self):
        self.assertEqual(self.quente(2, self.h2), [])
        self.assertEqual(self.quente(2, lambda: self.h2), [])

    def test_troca_retirada_e_extra_pelo_hash_e_pela_contagem(self):
        self.assertEqual(self.quente(2, '9' * 64), ['evento_diferente'])
        self.assertEqual(self.quente(1, 'x'), ['evento_retirado'])
        self.assertEqual(self.quente(0, None), ['registro_ausente'])
        self.assertEqual(self.quente(3, '9' * 64), ['evento_sem_linha'])

    def test_conjunto_acha_pasta_sumida_e_registro_sem_linha(self):
        outro = _id()
        self.assertEqual(livro.conferir_conjunto(self.root, CASO, 'falso', [self.r]), [])
        self.assertEqual([p['problema'] for p in livro.conferir_conjunto(self.root, CASO, 'falso', [])], ['registro_ausente'])
        self.assertEqual([p['problema'] for p in livro.conferir_conjunto(self.root, CASO, 'falso', [self.r, outro])], ['registro_sem_linha'])

    def test_registro_com_eventos_que_o_livro_nao_conhece_e_evento_sem_linha(self):
        self.assertEqual(self.quente(1, 'x', registro=_id()), ['evento_sem_linha'])

    def test_caso_sem_livro_nao_acusa_nada_aqui(self):
        self.assertEqual(livro.conferir_registro(self.root, 'beta', 'falso', _id(), 1, 'x'), [])
        self.assertEqual(livro.conferir_conjunto(self.root, 'beta', 'falso', ['F' + 'a' * 32]), [])


class AtestadoTest(Base):
    """B1: o ``atestado`` é o retrato da ativação. Uma linha de atestado no fim do livro não legaliza troca nem truncamento."""

    def setUp(self):
        super().setUp()
        self.r = _id()
        self.gravar(self.r, 1, 'um')
        self.gravar(self.r, 2, 'dois')
        self.h1 = hashlib.sha256(self.conteudo('um')).hexdigest()
        self.h_forjado = hashlib.sha256(self.conteudo('forjado')).hexdigest()

    def ativar(self):
        livro.acrescentar(self.root, CASO, 'ativacao', por='caso_criado', registros=1, conjunto='0' * 64)

    def test_atestado_depois_da_ativacao_nao_legaliza_a_troca_do_ultimo_evento(self):
        self.ativar()
        self.arquivo(self.r, 2).write_bytes(self.conteudo('forjado'))
        with self.assertRaisesRegex(ValueError, 'atestado'):
            livro.acrescentar(self.root, CASO, 'atestado', c='falso', r=self.r, s=2, h=self.h_forjado)
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')])

    def test_atestado_com_sequencia_menor_nao_legaliza_o_truncamento(self):
        self.ativar()
        self.arquivo(self.r, 2).unlink()
        with self.assertRaises(ValueError):
            livro.acrescentar(self.root, CASO, 'atestado', c='falso', r=self.r, s=1, h=self.h1)
        self.assertEqual(self.problemas(), [('evento_retirado', 'adulteracao')])

    def test_linha_de_atestado_acrescentada_por_fora_com_o_servidor_vivo_quebra_o_livro(self):
        self.ativar()
        self.assertEqual(self.problemas(), [])  # o processo guarda a cadeia: o cache está cheio
        self.arquivo(self.r, 2).write_bytes(self.conteudo('forjado'))
        ponta = livro.ponta(self.root, CASO)
        linha = {'n': ponta['linhas'] + 1, 'tipo': 'atestado', 'em': '2026-11-29T12:00:00', 'a': ponta['hash'], 'c': 'falso', 'r': self.r, 's': 2, 'h': self.h_forjado}
        with open(self.caminho(), 'ab') as arquivo:
            arquivo.write(livro._serializar(linha) + b'\n')
        achados = self.problemas()
        self.assertIn(('livro_quebrado', 'adulteracao'), achados)
        with self.assertRaisesRegex(ValueError, 'não confere'):
            self.gravar(_id(), 1, 'y')

    def test_antes_da_ativacao_o_atestado_so_avanca_e_nao_vale_com_gravacao_pendente(self):
        novo = _id()
        livro.acrescentar(self.root, CASO, 'atestado', c='falso', r=novo, s=2, h='5' * 64)
        for sequencia in (1, 2):
            with self.subTest(sequencia=sequencia), self.assertRaises(ValueError):
                livro.acrescentar(self.root, CASO, 'atestado', c='falso', r=novo, s=sequencia, h='6' * 64)
        pendente = _id()
        livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=pendente, s=1, h='7' * 64)
        with self.assertRaises(ValueError):
            livro.acrescentar(self.root, CASO, 'atestado', c='falso', r=pendente, s=1, h='7' * 64)
        livro.acrescentar(self.root, CASO, 'atestado', c='falso', r=novo, s=3, h='8' * 64)

    def test_a_reconciliacao_do_operador_so_acrescenta_e_fica_numa_lista_propria(self):
        self.ativar()
        with self.assertRaises(ValueError):
            livro.acrescentar(self.root, CASO, 'reconciliacao', c='falso', r=self.r, s=2, h=self.h_forjado, por='operador')
        self.arquivo(self.r, 3).write_bytes(self.conteudo('de uma versão antiga'))
        h3 = hashlib.sha256(self.conteudo('de uma versão antiga')).hexdigest()
        livro.acrescentar(self.root, CASO, 'reconciliacao', c='falso', r=self.r, s=3, h=h3, por='operador')
        achado = livro.verificar(self.root, CASO)
        self.assertEqual([(x['r'], x['s'], x['por']) for x in achado['reconciliacoes']], [(self.r, 3, 'operador')])
        self.assertEqual(achado['problemas'], [])


class LivroEstranhoTest(Base):
    """B3: o verificador devolve problema, nunca lança, diante de livro ou evento que o sistema de arquivos ou o JSON não deixam ler."""

    def assegurar_que_nao_lanca(self):
        livro.esquecer_cache()
        achados = livro.conferir(self.root, CASO)
        verificado = livro.verificar(self.root, CASO)
        ponta = livro.ponta(self.root, CASO)
        return achados, verificado, ponta

    def test_linha_com_centenas_de_milhares_de_colchetes_e_livro_quebrado_nao_excecao(self):
        self.gravar(_id(), 1, 'x')
        with open(self.caminho(), 'ab') as arquivo:
            arquivo.write(b'[' * 200000 + b']' * 200000 + b'\n')
        achados, verificado, ponta = self.assegurar_que_nao_lanca()
        self.assertIn(('livro_quebrado', 'adulteracao'), [(p['problema'], p['gravidade']) for p in achados])
        self.assertEqual(ponta['linhas'], 2)
        self.assertTrue(verificado['problemas'])

    def test_livro_jsonl_que_e_pasta_e_livro_ilegivel(self):
        self.caminho().mkdir(parents=True)
        achados, verificado, ponta = self.assegurar_que_nao_lanca()
        self.assertEqual([(p['problema'], p['gravidade']) for p in achados], [('livro_ilegivel', 'adulteracao')])
        self.assertEqual(ponta, {'linhas': 0, 'hash': None})
        with self.assertRaisesRegex(ValueError, 'não confere'):
            livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='1' * 64)

    def test_pasta_do_livro_que_e_um_arquivo_e_livro_ilegivel(self):
        (self.root / 'casos' / CASO / livro.PASTA).write_bytes(b'nao sou uma pasta')
        achados, verificado, ponta = self.assegurar_que_nao_lanca()
        self.assertEqual([(p['problema'], p['gravidade']) for p in achados], [('livro_ilegivel', 'adulteracao')])
        with self.assertRaises(ValueError):
            livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='1' * 64)

    def test_evento_que_e_pasta_e_evento_ilegivel(self):
        r = _id()
        self.gravar(r, 1, 'x')
        self.arquivo(r, 1).unlink()
        self.arquivo(r, 1).mkdir()
        achados, verificado, _ = self.assegurar_que_nao_lanca()
        self.assertEqual([(p['problema'], p['gravidade']) for p in achados], [('evento_ilegivel', 'adulteracao')])
        self.assertEqual([p['problema'] for p in verificado['problemas']], ['evento_ilegivel'])

    def test_evento_que_e_pasta_nao_encerra_a_pendencia(self):
        r = _id()
        n = livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=r, s=1, h='1' * 64)
        self.arquivo(r, 1).mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'não pôde ser lido'):
            livro.encerrar_pendencia(self.root, CASO, n, self.arquivo(r, 1), por='partida')


class VocabularioFechadoTest(Base):
    """B4: nada de texto livre no livro. Nome e frase não cabem; código fechado, hash, número e id no formato do mecanismo, sim."""

    def test_a_ativacao_nao_aceita_nome_de_quem_ativou(self):
        for por in ('Maria da Silva, fonte do caso', 'operador: maria', '', 'sistema'):
            with self.subTest(por=por), self.assertRaises(ValueError):
                livro.acrescentar(self.root, CASO, 'ativacao', por=por, registros=0, conjunto='0' * 64)
        livro.acrescentar(self.root, CASO, 'ativacao', por='caso_criado', registros=0, conjunto='0' * 64)

    def test_o_registro_so_aceita_o_formato_dos_ids_nunca_um_nome(self):
        for r in ('Maria.da.Silva_D001', 'Maria', 'f' + 'a' * 32, 'F' + 'a' * 31, 'F' + 'a' * 33, 'F' + 'g' * 32):
            with self.subTest(r=r), self.assertRaises(ValueError):
                livro.acrescentar(self.root, CASO, 'atestado', c='falso', r=r, s=1, h='1' * 64)
        livro.acrescentar(self.root, CASO, 'atestado', c='falso', r=_id(), s=1, h='1' * 64)

    def test_a_colecao_e_um_nome_fechado_ou_um_mecanismo_registrado(self):
        with self.assertRaises(ValueError):
            livro.acrescentar(self.root, CASO, 'atestado', c='maria_silva', r=_id(), s=1, h='1' * 64)
        livro.acrescentar(self.root, CASO, 'atestado', c='origens', r='O' + 'a' * 32, s=1, h='1' * 64)

    def test_a_razao_e_um_codigo_e_so_cabe_onde_o_operador_age(self):
        r = _id()
        n = livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=r, s=1, h='1' * 64)
        for razao in ('a fonte Maria pediu', '', 'x' * 400, ['outra']):
            with self.subTest(razao=razao), self.assertRaises(ValueError):
                livro.acrescentar(self.root, CASO, 'abandono', de=n, por='operador', razao=razao)
        with self.assertRaises(ValueError):
            livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='2' * 64, razao='outra')
        livro.acrescentar(self.root, CASO, 'abandono', de=n, por='operador', razao='queda_na_gravacao')

    def test_a_data_e_inteira_e_existe_nada_vem_depois_dela(self):
        base = {'n': 1, 'tipo': 'ativacao', 'a': None, 'por': 'caso_criado', 'registros': 0, 'conjunto': '0' * 64}
        self.assertIsNone(livro.Livro().verificar({**base, 'em': '2026-11-29T12:00:00'}))
        for em in ('2026-11-29T12:00:00 Maria da Silva', '2026-11-29T12:00:00Z', '2026-13-45T25:61:61', '2026-11-29', 20261129, None):
            with self.subTest(em=em):
                self.assertEqual(livro.Livro().verificar({**base, 'em': em}), 'data inválida')

    def test_numeros_com_limite(self):
        with self.assertRaises(ValueError):
            livro.acrescentar(self.root, CASO, 'atestado', c='falso', r=_id(), s=10 ** 12, h='1' * 64)
        with self.assertRaises(ValueError):
            livro.acrescentar(self.root, CASO, 'ativacao', por='caso_criado', registros=-1, conjunto='0' * 64)


class CasoApagadoTest(Base):
    """R3: gravar num caso apagado não recria a pasta; o caso recriado com o mesmo id volta a gravar."""

    def test_gravar_num_caso_que_nao_existe_nao_recria_casos_caso(self):
        with self.assertRaisesRegex(ValueError, 'não encontrada'):
            livro.acrescentar(self.root, 'beta', 'intencao', c='falso', r=_id(), s=1, h='1' * 64)
        with self.assertRaises(ValueError):
            with livro.gravacao(self.root, 'beta', 'falso', _id(), 1, '1' * 64, self.root / 'x.json', anterior=None):
                pass
        self.assertFalse((self.root / 'casos' / 'beta').exists())
        self.assertFalse((self.root / 'casos' / CASO / 'beta').exists())

    def test_caso_apagado_e_recriado_com_o_mesmo_id_no_mesmo_processo_volta_a_gravar(self):
        import shutil
        self.gravar(_id(), 1, 'antes')
        self.assertEqual(livro.ponta(self.root, CASO)['linhas'], 2)
        shutil.rmtree(self.root / 'casos' / CASO)
        self.assertEqual(livro.ponta(self.root, CASO), {'linhas': 0, 'hash': None}, 'sem o caso não há livro')
        self.assertEqual(livro.conferir(self.root, CASO), [])
        (self.root / 'casos' / CASO).mkdir()
        self.gravar(_id(), 1, 'depois')
        self.assertEqual(livro.verificar(self.root, CASO)['linhas'], 2)
        self.assertEqual(self.problemas(), [])

    def test_esquecer_o_caso_deixa_quem_recomeca_o_livro_sem_a_cadeia_antiga(self):
        import shutil
        self.gravar(_id(), 1, 'antes')
        shutil.rmtree(self.root / 'casos' / CASO)
        (self.root / 'casos' / CASO).mkdir()
        with self.assertRaises(ValueError):  # o arquivo sumiu com o servidor vivo: é «reescrito» até alguém dizer que o livro recomeça
            self.gravar(_id(), 1, 'depois')
        livro.esquecer_caso(self.root, CASO)
        self.gravar(_id(), 1, 'depois')
        self.assertEqual(self.problemas(), [])


class CorridaTest(Base):
    """R1: quem lê, concorrendo com quem grava, não acusa adulteração que não houve."""

    def test_arquivo_lido_antes_da_gravacao_terminar_nao_e_reescrito(self):
        from unittest import mock
        self.gravar(_id(), 1, 'x')
        self.gravar(_id(), 1, 'y')
        livro.ponta(self.root, CASO)  # o cache está cheio
        real = livro._ler_bytes
        chamadas = []

        def curto_na_primeira(caminho):
            chamadas.append(1)
            dados = real(caminho)
            return dados[:len(dados) // 2] if len(chamadas) == 1 else dados
        with mock.patch.object(livro, '_ler_bytes', side_effect=curto_na_primeira):
            conferencia = livro.Conferencia(self.root, CASO)
        self.assertEqual(conferencia.achados, [], 'os bytes lidos eram de antes da gravação que terminou: relê sob a trava do cache antes de acusar')

    def test_a_adulteracao_que_some_na_segunda_leitura_nao_e_acusada_e_a_que_fica_e(self):
        r = _id()
        self.gravar(r, 1, 'x')
        leituras = []

        def pastas_instavel(root, caso):
            leituras.append(1)
            return {} if len(leituras) == 1 else {p.name: p for p in self.base.glob('F*')}
        livro.registrar_mecanismo('falso', pastas_instavel)
        self.assertEqual(livro.conferir(self.root, CASO), [], 'a primeira listagem era de antes da gravação')
        self.assertGreaterEqual(len(leituras), 2)
        self.arquivo(r, 1).unlink()
        livro.registrar_mecanismo('falso', self.pastas)
        self.assertEqual(self.problemas(), [('registro_ausente', 'adulteracao')], 'o que persiste na segunda leitura continua acusado')

    def test_leitores_concorrendo_com_quem_grava_nunca_acusam_adulteracao(self):
        parar = threading.Event()
        falsos = []

        def ler():
            while not parar.is_set():
                try:
                    falsos.extend(p for p in livro.conferir(self.root, CASO) if p['gravidade'] == 'adulteracao')
                except Exception as erro:  # noqa: BLE001 - a exceção também reprova o teste
                    falsos.append(repr(erro))
        leitores = [threading.Thread(target=ler) for _ in range(3)]
        for fio in leitores:
            fio.start()
        try:
            for _ in range(25):
                self.gravar(_id(), 1, 'x')
        finally:
            parar.set()
            for fio in leitores:
                fio.join()
        self.assertEqual(falsos, [])
        self.assertEqual(livro.verificar(self.root, CASO)['problemas'], [])

    def test_encerrar_a_pendencia_de_uma_gravacao_viva_neste_processo_e_recusado(self):
        r = _id()
        dados = self.conteudo('x')
        destino = self.arquivo(r, 1)
        with livro.gravacao(self.root, CASO, 'falso', r, 1, hashlib.sha256(dados).hexdigest(), destino, anterior=None) as n:
            with self.assertRaisesRegex(ValueError, 'em andamento'):
                livro.encerrar_pendencia(self.root, CASO, n, destino, por='partida')
            destino.parent.mkdir(parents=True)
            destino.write_bytes(dados)
        self.assertEqual(self.problemas(), [])
        self.assertEqual(livro._carregar(self.caminho())[0].abandonos, [])
        n2 = livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='1' * 64)
        self.assertEqual(livro.encerrar_pendencia(self.root, CASO, n2, self.root / 'nao-existe.json', por='partida'), 'abandonada')


class SegundaLeituraNegadaTest(Base):
    """B3' da Coruja: com adulteração, a segunda leitura pega a trava; se o sistema nega abri-la, vale a primeira leitura e o verificador devolve o problema, não lança."""

    def setUp(self):
        super().setUp()
        self.r = _id()
        self.gravar(self.r, 1, 'x')
        self.arquivo(self.r, 1).write_bytes(self.conteudo('forjado'))  # evento trocado: adulteração
        livro.esquecer_cache()

    def achados(self):
        todos = livro.conferir(self.root, CASO)
        verificado = livro.verificar(self.root, CASO)
        return [(p['problema'], p['gravidade']) for p in todos], [(p['problema'], p['gravidade']) for p in verificado['problemas']]

    def negar_a_trava(self, erro):
        real = os.open

        def negado(caminho, *argumentos, **opcoes):
            if Path(caminho).name == livro.TRAVA:
                raise erro
            return real(caminho, *argumentos, **opcoes)
        from unittest import mock
        return mock.patch.object(livro.os, 'open', side_effect=negado)

    def test_a_trava_que_e_uma_pasta_nao_faz_o_verificador_lancar(self):
        trava = self.caminho().parent / livro.TRAVA
        trava.unlink()
        trava.mkdir()
        self.assertEqual(self.achados(), ([('evento_diferente', 'adulteracao')], [('evento_diferente', 'adulteracao')]))

    def test_o_sistema_negar_abrir_a_trava_nao_faz_o_verificador_lancar(self):
        with self.negar_a_trava(PermissionError(13, 'Permission denied')):
            self.assertEqual(self.achados(), ([('evento_diferente', 'adulteracao')], [('evento_diferente', 'adulteracao')]))

    def test_copia_so_para_leitura_integra_da_nada_e_adulterada_da_o_problema(self):
        """O operador confere o backup, montado só para leitura: não consegue abrir a trava para escrever (EROFS)."""
        import errno
        self.arquivo(self.r, 1).write_bytes(self.conteudo('x'))  # a cópia íntegra
        with self.negar_a_trava(OSError(errno.EROFS, 'Read-only file system')):
            self.assertEqual(self.achados(), ([], []))
            self.arquivo(self.r, 1).write_bytes(self.conteudo('forjado'))  # a cópia adulterada
            self.assertEqual(self.achados(), ([('evento_diferente', 'adulteracao')], [('evento_diferente', 'adulteracao')]))

    def test_sem_permissao_na_pasta_do_caso_nao_faz_o_verificador_lancar(self):
        from unittest import mock
        alvo = self.root / 'casos' / CASO
        real = Path.is_dir

        def sem_permissao(este):
            if este == alvo:
                raise PermissionError(13, 'Permission denied')
            return real(este)
        livro.esquecer_cache()
        with mock.patch.object(Path, 'is_dir', autospec=True, side_effect=sem_permissao):
            achados, verificado = self.achados()
            ponta = livro.ponta(self.root, CASO)
        self.assertEqual(achados, [('livro_ilegivel', 'adulteracao')])
        self.assertEqual(verificado, [('livro_ilegivel', 'adulteracao')])
        self.assertEqual(ponta, {'linhas': 0, 'hash': None})
        with mock.patch.object(Path, 'is_dir', autospec=True, side_effect=sem_permissao), self.assertRaises(ValueError):
            livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='1' * 64)


class VerificadorTest(Base):
    def test_a_cli_imprime_a_ponta_e_sai_com_1_so_se_houver_adulteracao(self):
        import contextlib
        import io
        import verificar_livro
        r = _id()
        self.gravar(r, 1, 'x')
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            self.assertEqual(verificar_livro.main([CASO, '--raiz', str(self.root)]), 0)
        dito = json.loads(saida.getvalue())
        self.assertEqual((dito['linhas'], dito['problemas']), (2, []))
        self.arquivo(r, 1).write_bytes(self.conteudo('forjado'))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(verificar_livro.main([CASO, '--raiz', str(self.root)]), 1)


class VariasLinhasTest(Base):
    def test_varias_linhas_vao_num_write_so_e_encadeiam(self):
        r1, r2 = _id(), _id()
        numeros = livro.acrescentar_varias(self.root, CASO, [
            ('intencao', {'c': 'falso', 'r': r1, 's': 1, 'h': '1' * 64}), ('confirmacao', {'de': 1}),
            ('intencao', {'c': 'falso', 'r': r2, 's': 1, 'h': '2' * 64}), ('confirmacao', {'de': 3})])
        self.assertEqual(numeros, [1, 2, 3, 4])
        livro.esquecer_cache()
        self.assertEqual(livro.verificar(self.root, CASO)['linhas'], 4)

    def test_uma_linha_que_nao_cabe_recusa_o_lote_inteiro_e_nada_e_gravado(self):
        r1 = _id()
        with self.assertRaises(ValueError):
            livro.acrescentar_varias(self.root, CASO, [('intencao', {'c': 'falso', 'r': r1, 's': 1, 'h': '1' * 64}), ('confirmacao', {'de': 99})])
        self.assertFalse(self.caminho().exists())
        self.assertEqual(livro.ponta(self.root, CASO), {'linhas': 0, 'hash': None}, 'o mapa em memória não ficou adiantado')
        livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=r1, s=1, h='1' * 64)
        self.assertEqual(livro.ponta(self.root, CASO)['linhas'], 1)

    def test_gravacao_curta_e_completada_ate_o_fim_e_a_linha_fica_inteira(self):
        """B2: ``os.write`` devolve menos bytes do que o pedido (disco quase cheio) e a chamada tem de gravar o resto, não dizer que deu certo com meia linha."""
        from unittest import mock
        real = os.write

        def curto(descritor, dados):
            return real(descritor, dados[:max(1, len(dados) // 2)])
        with mock.patch.object(livro.os, 'write', side_effect=curto):
            livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='1' * 64)
        self.assertTrue(self.caminho().read_bytes().endswith(b'\n'))
        livro.esquecer_cache()
        self.assertEqual(livro.verificar(self.root, CASO)['linhas'], 1)
        self.assertEqual(livro.ponta(self.root, CASO)['linhas'], 1)

    def test_gravacao_que_falha_no_meio_volta_o_arquivo_ao_que_era_e_lanca(self):
        from unittest import mock
        real = os.write
        self.gravar_um = _id()
        livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=self.gravar_um, s=1, h='1' * 64)
        antes = self.caminho().read_bytes()
        chamadas = []

        def meio(descritor, dados):
            chamadas.append(1)
            if len(chamadas) == 1:
                return real(descritor, dados[:len(dados) // 2])
            raise OSError(28, 'disco cheio')
        with mock.patch.object(livro.os, 'write', side_effect=meio), self.assertRaises(OSError):
            livro.acrescentar(self.root, CASO, 'confirmacao', de=1)
        self.assertEqual(self.caminho().read_bytes(), antes, 'nada da linha que falhou ficou no livro')
        self.assertEqual(livro.verificar(self.root, CASO)['linhas'], 1)
        livro.acrescentar(self.root, CASO, 'confirmacao', de=1)
        self.assertEqual(livro.verificar(self.root, CASO)['linhas'], 2)

    def test_falha_no_write_nao_deixa_o_mapa_adiantado(self):
        from unittest import mock
        with mock.patch.object(livro.os, 'write', side_effect=OSError('disco cheio')), self.assertRaises(OSError):
            livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='1' * 64)
        self.assertEqual(livro.ponta(self.root, CASO)['linhas'], 0)
        livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='1' * 64)
        self.assertEqual(livro.verificar(self.root, CASO)['linhas'], 1)


if __name__ == '__main__':
    unittest.main()
