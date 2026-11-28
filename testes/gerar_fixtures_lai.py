"""Gera as respostas REAIS das rotas de LAI (servidor do Prumo, 1803722) como fixtures sintéticas para os testes da tela (testes/fixtures/lai/*.json).

Uso, na raiz do projeto: ``python testes/gerar_fixtures_lai.py``. Dados fictícios; "hoje" fixo em 23/12/2026. Rodar de novo quando o servidor da LAI mudar o formato."""
import json, sys, unittest
from pathlib import Path
from unittest.mock import patch
RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts')); sys.path.insert(0, str(RAIZ / 'testes'))
import lai, rotas_lai
from test_lai_registro import Base, ANA, HOJE, rid
SAIDA = RAIZ / 'testes' / 'fixtures' / 'lai'
FED = {'esfera': 'federal', 'poder': 'executivo'}
CASO = 'alpha'


class Gerar(Base):
    def setUp(self):
        super().setUp()
        p = patch.object(lai, 'hoje_no_sistema', return_value=HOJE); p.start(); self.addCleanup(p.stop)

    def rota(self, op, dados):
        return rotas_lai.executar(self.root, op, dados, ANA, None)

    def evento(self, pedido, tipo, dados=None, **extra):
        return self.rota('lai-evento', {'caso': CASO, 'id': pedido['id'], 'requisicao_id': rid(), 'anterior_sha256': pedido['sha256'], 'autor': 'Ana Lima',
                                        'tipo': tipo, 'dados': dados or {}, **extra})

    def test_gerar(self):
        SAIDA.mkdir(parents=True, exist_ok=True)
        def gravar(nome, dados): (SAIDA / f'{nome}.json').write_text(json.dumps(dados, ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')
        gravar('perfis', self.rota('lai-perfis', {'caso': CASO}))
        gravar('calcular_federal', self.rota('lai-calcular', {'caso': CASO, **FED, 'data': '2026-12-04', 'hora': '20:10', 'fuso': 'America/Sao_Paulo'}))
        gravar('calcular_incompleto', self.rota('lai-calcular', {'caso': CASO, **FED}))
        gravar('calcular_sem_perfil', self.rota('lai-calcular', {'caso': CASO, 'esfera': 'municipal', 'poder': 'executivo', 'uf': 'SP', 'municipio': 'Vila Serena',
                                                                     'data': '2026-12-04', 'hora': '20:10', 'fuso': 'America/Sao_Paulo'}))
        gravar('calcular_poder_sem_perfil', self.rota('lai-calcular', {'caso': CASO, 'esfera': 'federal', 'poder': 'legislativo', 'data': '2026-12-04', 'hora': '10:00', 'fuso': 'America/Sao_Paulo'}))
        criado = self.rota('lai-criar', self.protocolo())
        gravar('pedido_aguardando', self.rota('lai-detalhe', {'caso': CASO, 'id': criado['id']}))
        gravar('lista', self.rota('lai-listar', {'caso': CASO}))
        negada = self.evento(criado, 'resposta', {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-12-22'})
        gravar('evento_resposta_negada', negada)
        gravar('pedido_negado', self.rota('lai-detalhe', {'caso': CASO, 'id': criado['id']}))
        gravar('texto_recurso', self.rota('lai-texto-recurso', {'caso': CASO, 'id': criado['id']}))
        # a hora do protocolo corrigida (a contagem muda: o prazo prorrogado passa de 06/01 para 04/01)
        corrigivel = self.rota('lai-criar', self.protocolo())
        gravar('evento_correcao_hora', self.evento(corrigivel, 'correcao', {'corrige': 1, 'motivo': 'Hora conferida no comprovante', 'dados': {'hora': '18:10'}}))
        gravar('pedido_corrigido', self.rota('lai-detalhe', {'caso': CASO, 'id': corrigivel['id']}))
        gravar('evento_dia_sem_expediente', self.evento(self.rota('lai-detalhe', {'caso': CASO, 'id': corrigivel['id']}), 'dia_sem_expediente',
                                                        {'data': '2026-12-28', 'tipo_de_dia': 'ponto_facultativo', 'fonte': 'Aviso no site do órgão'}))
        # prazos informados pela pessoa (perfil conferido: false): toda data calculada leva a marca "não conferidos pelo Vlado" (P45)
        informado = self.rota('lai-criar', self.protocolo(esfera='municipal', poder='executivo', uf='SP', municipio='Vila Serena', orgao='Prefeitura de Vila Serena', numero='2026/0042',
            prazos_informados={'norma': {'nome': 'Resolução 12/2020', 'artigo': 'art. 5º', 'url': 'https://exemplo.gov.br/resolucao-12-2020'}, 'resposta_dias': 20, 'prorrogacao_dias': 10,
                               'tipo_dia': 'corridos', 'inicio': 'dia_seguinte', 'instancias': [{'nome': 'Prefeito', 'recorrer_dias': 10, 'decidir_dias': 5}]}))
        gravar('pedido_informado', self.rota('lai-detalhe', {'caso': CASO, 'id': informado['id']}))
        outro = self.rota('lai-criar', self.protocolo(data='2026-10-01', hora='10:00'))
        gravar('pedido_antigo_detalhe', self.rota('lai-detalhe', {'caso': CASO, 'id': outro['id']}))
        try:
            gravar('duplicar', self.rota('lai-duplicar', {'caso': CASO, 'id': outro['id'], 'requisicao_id': rid(), 'autor': 'Ana Lima'}))
        except ValueError as erro:
            gravar('duplicar_erro', {'erro': str(erro)})


if __name__ == '__main__':
    unittest.main(argv=['x', 'Gerar'], exit=False)
