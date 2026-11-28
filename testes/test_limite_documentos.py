"""PROD-05: o limite de documentos por apuração, numa função única.

O padrão sobe de 20 para 200 e vem de ``limites.py``; o operador ajusta por redação em configuracao.json (o dono não aumenta o próprio limite). A recusa
leva a conta; o inventário devolve ``{usados, limite, restante, de_onde}``. O cadastro, a análise e a criação do caso leem a mesma função. Sem modelo e
sem rede.
"""
import base64
import json
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import comum
import interface_pesquisa
import limites
import rotas_documentos
from fixture_achados import Ambiente


def com_config(root, **mudancas):
    caminho = root / 'configuracao.json'
    config = json.loads(caminho.read_text(encoding='utf-8'))
    for chave, valor in mudancas.items():
        if valor is ...:
            config.pop(chave, None)
        else:
            config[chave] = valor
    caminho.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')


def envio(nome='novo.txt', texto='Documento sintético novo.'):
    arquivo = {'nome': nome, 'base64': base64.b64encode(texto.encode('utf-8')).decode('ascii')}
    return {'caso': 'alpha', 'novo': False, 'arquivos': [arquivo], 'aviso_sigilo': rotas_documentos.VERSAO_AVISO}


class Base(unittest.TestCase):
    def setUp(self):
        env, _ = Ambiente.copia_completa()
        self.addCleanup(env.cleanup)
        self.root = env.root
        shutil.rmtree(self.root / 'acesso', ignore_errors=True)  # sem contas: consultar o limite não pode criar o banco
        self.manifesto = self.root / 'casos/alpha/manifesto.json'
        self.total = len(json.loads(self.manifesto.read_text(encoding='utf-8'))['documentos'])


class FuncaoUnicaTest(Base):
    def test_o_padrao_e_200_e_vem_de_limites(self):
        com_config(self.root, maximo_documentos_inicial=..., limites={'tokens_por_consulta': 3_000_000, 'tokens_por_dia': 30_000_000})
        self.assertEqual(limites.documentos_por_apuracao(self.root, 'alpha'), {'limite': 200, 'de_onde': 'padrao'})
        self.assertEqual(limites.documentos_por_apuracao(self.root), {'limite': 200, 'de_onde': 'padrao'})
        self.assertEqual(limites.PADROES['documentos_por_apuracao'], 200)

    def com_banco_de_contas(self):
        (self.root / 'acesso').mkdir(exist_ok=True)
        (self.root / 'acesso' / 'contas.sqlite').write_bytes(b'')  # só a existência conta: a posse vem do acesso.posse simulado

    def test_a_ordem_organizacao_instalacao_chave_antiga_padrao(self):
        self.com_banco_de_contas()
        base = {'tokens_por_consulta': 3_000_000, 'tokens_por_dia': 30_000_000}
        com_config(self.root, maximo_documentos_inicial=20, limites=base)
        self.assertEqual(limites.documentos_por_apuracao(self.root, 'alpha'), {'limite': 20, 'de_onde': 'instalacao'}, 'a chave antiga ainda vale')
        com_config(self.root, limites={**base, 'documentos_por_apuracao': 50})
        self.assertEqual(limites.documentos_por_apuracao(self.root, 'alpha'), {'limite': 50, 'de_onde': 'instalacao'})
        com_config(self.root, limites={**base, 'documentos_por_apuracao': 50, 'documentos_por_apuracao_por_organizacao': {'redacao-a': 500}})
        with patch('acesso.posse', return_value={'organizacao': 'redacao-a'}):
            self.assertEqual(limites.documentos_por_apuracao(self.root, 'alpha'), {'limite': 500, 'de_onde': 'organizacao'})
            self.assertEqual(limites.documentos_por_apuracao(self.root), {'limite': 50, 'de_onde': 'instalacao'}, 'sem apuração só vale o da instalação')
        with patch('acesso.posse', return_value={'organizacao': 'redacao-b'}):
            self.assertEqual(limites.documentos_por_apuracao(self.root, 'alpha')['de_onde'], 'instalacao', 'outra redação não leva o ajuste')
        with patch('acesso.posse', side_effect=OSError('sem banco de contas')):
            self.assertEqual(limites.documentos_por_apuracao(self.root, 'alpha')['limite'], 50)

    def test_o_banco_de_contas_e_o_do_acesso_mesmo_com_vlado_acesso_fora_da_pasta_padrao(self):
        """Coruja (R1 de 378521d): o caminho fixo acesso/contas.sqlite fazia o ajuste da redação sumir quando VLADO_ACESSO aponta para fora."""
        import os
        fora = self.root / 'dados_de_acesso'
        fora.mkdir()
        (fora / 'contas.sqlite').write_bytes(b'')
        com_config(self.root, limites={'documentos_por_apuracao': 50, 'documentos_por_apuracao_por_organizacao': {'redacao-a': 500}})
        with patch.dict(os.environ, {'VLADO_ACESSO': str(fora / 'acesso.json')}), patch('acesso.posse', return_value={'organizacao': 'redacao-a'}):
            self.assertEqual(limites.documentos_por_apuracao(self.root, 'alpha'), {'limite': 500, 'de_onde': 'organizacao'})
        with patch.dict(os.environ, {'VLADO_ACESSO': str(self.root / 'outro_lugar' / 'acesso.json')}), patch('acesso.posse', return_value={'organizacao': 'redacao-a'}):
            self.assertEqual(limites.documentos_por_apuracao(self.root, 'alpha')['de_onde'], 'instalacao', 'sem banco no caminho do acesso: não consulta')

    def test_a_configuracao_invalida_e_recusada(self):
        for ruim in ({'documentos_por_apuracao': 0}, {'documentos_por_apuracao': '200'}, {'documentos_por_apuracao_por_organizacao': [1]},
                     {'documentos_por_apuracao_por_organizacao': {'a': 0}}, {'documentos_por_apuracao_por_organizacao': {'': 5}},
                     {'documentos_por_apuracao_por_organizacao': {'a': '5'}}):
            with self.subTest(ruim=ruim):
                com_config(self.root, limites=ruim)
                with self.assertRaises(ValueError):
                    limites.documentos_por_apuracao(self.root, 'alpha')


class LeituraPuraTest(Base):
    def test_consultar_o_limite_e_o_inventario_nao_criam_o_banco_de_contas(self):
        """Achado ao rodar test_leituras_puras: ``acesso.posse`` abre (e cria) o banco; uma leitura pura não grava nada."""
        antes = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob('*'))
        limites.documentos_por_apuracao(self.root, 'alpha')
        interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})
        self.assertEqual(sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob('*')), antes)
        self.assertFalse((self.root / 'acesso').exists())


class CadastroTest(Base):
    def test_a_recusa_leva_a_conta_e_nada_e_cadastrado(self):
        com_config(self.root, limites={'documentos_por_apuracao': self.total})
        antes = self.manifesto.read_bytes()
        with self.assertRaises(ValueError) as capturado:
            rotas_documentos.receber_documentos(self.root, envio())
        mensagem = str(capturado.exception)
        self.assertIn(f'a apuração tem {self.total} de {self.total} documentos (definido nesta instalação)', mensagem)
        self.assertIn('este lote traz 1 novo(s) e faltam 1 vaga(s)', mensagem)
        self.assertIn('Nenhum arquivo deste lote foi confirmado', mensagem)
        self.assertIn('peça ao operador para ampliar o limite', mensagem)
        self.assertEqual(self.manifesto.read_bytes(), antes)
        import erros
        self.assertEqual(erros.codigo_de(mensagem), ('limite_de_documentos', {'usados': self.total, 'limite': self.total, 'faltam': 1}))

    def test_a_recusa_tem_um_codigo_para_traduzir_com_os_parametros_em_qualquer_origem(self):
        import erros
        for origem in ('organizacao', 'instalacao', 'padrao'):
            mensagem = limites.recusa_de_documentos({'limite': 20, 'de_onde': origem}, 18, 5)
            self.assertEqual(erros.codigo_de(mensagem), ('limite_de_documentos', {'usados': 18, 'limite': 20, 'faltam': 3}), origem)

    def test_o_ajuste_da_organizacao_libera_o_lote_e_o_documento_repetido_nao_conta(self):
        (self.root / 'acesso').mkdir(exist_ok=True)
        (self.root / 'acesso' / 'contas.sqlite').write_bytes(b'')
        com_config(self.root, limites={'documentos_por_apuracao': self.total, 'documentos_por_apuracao_por_organizacao': {'redacao-a': self.total + 5}})
        with patch('acesso.posse', return_value={'organizacao': 'redacao-a'}):
            rotas_documentos.receber_documentos(self.root, envio())
        self.assertEqual(len(json.loads(self.manifesto.read_text(encoding='utf-8'))['documentos']), self.total + 1)
        with patch('acesso.posse', return_value=None):  # o mesmo arquivo de novo (mesmo hash): não é documento novo
            rotas_documentos.receber_documentos(self.root, envio(nome='novo-de-novo.txt'))
        self.assertEqual(len(json.loads(self.manifesto.read_text(encoding='utf-8'))['documentos']), self.total + 1)

    def test_com_o_padrao_novo_um_lote_acima_de_20_entra(self):
        com_config(self.root, maximo_documentos_inicial=..., limites={})
        self.assertGreater(limites.documentos_por_apuracao(self.root, 'alpha')['limite'], 20)


class InventarioTest(Base):
    def test_o_inventario_devolve_usados_limite_restante_e_de_onde(self):
        com_config(self.root, limites={'documentos_por_apuracao': self.total + 3})
        resposta = interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})
        self.assertEqual(resposta['limite_de_documentos'], {'usados': self.total, 'limite': self.total + 3, 'restante': 3, 'de_onde': 'instalacao'})
        com_config(self.root, limites={'documentos_por_apuracao': 1})
        self.assertEqual(interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})['limite_de_documentos']['restante'], 0, 'nunca negativo')


class OutrosPontosTest(Base):
    def test_a_analise_e_a_criacao_do_caso_leem_a_mesma_funcao(self):
        com_config(self.root, limites={'documentos_por_apuracao': 1})
        import nova_rodada
        with self.assertRaisesRegex(ValueError, 'Corpus excede o limite'):
            nova_rodada._criar_rodada(self.root, 'R999', 'Pergunta sintética.', caso='alpha')
        self.assertEqual(limites.documentos_por_apuracao(self.root, 'alpha')['limite'], 1)

    def test_o_codigo_antigo_nao_le_mais_a_chave_direto(self):
        for nome in ('cadastrar_documentos.py', 'comum.py', 'nova_rodada.py', 'criar_caso.py'):
            fonte = (Path(__file__).resolve().parents[1] / 'scripts' / nome).read_text(encoding='utf-8')
            self.assertNotIn("config['maximo_documentos_inicial']", fonte, nome)
            self.assertNotIn("['maximo_documentos_inicial']", fonte, nome)


if __name__ == '__main__':
    unittest.main()
