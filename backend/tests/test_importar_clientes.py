import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from lxml import etree

from emissor.api.app import create_app
from emissor.nfse.client import DocumentoDistribuido
from emissor.nfse.xml_reader import NFSeDoc, extrair_tomador
from emissor.services.clientes import de_tomador, para_tomador
from emissor.services.importacao_adn import Leitor

from .conftest import SENHA_PFX, entrar_como_admin


@pytest.fixture
def api():
    with TestClient(create_app(iniciar_worker=False)) as c:
        entrar_como_admin(c)
        yield c


def _nota(base: bytes, cnpj: str, nome: str, dh: str, bairro: str = "CENTRO") -> bytes:
    return (
        base.replace(b"11222333000181", cnpj.encode())
        .replace(b"CLIENTE EXEMPLO LTDA", nome.encode())
        .replace(b"<dhProc>2026-08-07T17:24:23-03:00</dhProc>", f"<dhProc>{dh}</dhProc>".encode())
        .replace(b"<xBairro>CENTRO</xBairro></end>", f"<xBairro>{bairro}</xBairro></end>".encode())
    )


def test_cadastro_novo_zip_e_completar_sem_sobrescrever(api, nfse_exemplo_bytes):
    antiga = _nota(nfse_exemplo_bytes, "12345678000195", "NOME ANTIGO", "2026-01-10T10:00:00-03:00", "BAIRRO ANTIGO")
    nova = _nota(nfse_exemplo_bytes, "12345678000195", "NOME NOVO", "2026-08-10T10:00:00-03:00", "BAIRRO NOVO")
    outra = _nota(nfse_exemplo_bytes, "98765432000198", "OUTRO CLIENTE", "2026-08-01T10:00:00-03:00")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("pasta/antiga.xml", antiga)
        z.writestr("pasta/outra.xml", outra)
        z.writestr("pasta/leia-me.txt", "x")
    r = api.post(
        "/api/clientes/importar-xmls",
        files=[
            ("arquivos", ("nova.xml", nova)),
            ("arquivos", ("notas.zip", buf.getvalue())),
            ("arquivos", ("x.pdf", b"%PDF")),
        ],
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["notas_lidas"] == 3
    assert {c["documento"] for c in d["novos"]} == {"12345678000195", "98765432000198"}
    assert any(i["arquivo"] == "x.pdf" for i in d["ignorados"])
    c = api.get("/api/clientes/12345678000195").json()
    assert (c["nome"], c["bairro"]) == ("NOME NOVO", "BAIRRO NOVO")  # nota mais recente prevalece

    # Edição manual (sem e-mail) + nova importação: nada editado é sobrescrito; vazios são completados.
    api.put("/api/clientes/12345678000195", json={**c, "nome": "NOME EDITADO", "email": None, "fone": None})
    com_contato = nova.replace(b"</xNome><end>", b"</xNome><end>", 1).replace(
        b"<xBairro>BAIRRO NOVO</xBairro></end>", b"<xBairro>OUTRO</xBairro></end><fone>4830000001</fone>"
    )
    d = api.post("/api/clientes/importar-xmls", files=[("arquivos", ("n.xml", com_contato))]).json()
    assert [c["documento"] for c in d["completados"]] == ["12345678000195"]
    c = api.get("/api/clientes/12345678000195").json()
    assert c["nome"] == "NOME EDITADO" and c["bairro"] == "BAIRRO NOVO" and c["fone"] == "4830000001"


def test_nota_recebida_pelo_proprio_prestador_e_ignorada(api, nfse_exemplo_bytes, pfx_bytes):
    api.post("/api/certificado", files={"arquivo": ("c.pfx", pfx_bytes)}, data={"senha": SENHA_PFX})
    xmls = api.post("/api/onboarding/xmls", files=[("arquivos", ("n.xml", nfse_exemplo_bytes))]).json()
    api.post("/api/onboarding/concluir", json={"fiscal": xmls["fiscal"], "ambiente": "2", "serie": 1})
    propria = nfse_exemplo_bytes.replace(b"<toma><CNPJ>11222333000181", b"<toma><CNPJ>11444777000161")
    r = api.post("/api/clientes/importar-xmls", files=[("arquivos", ("p.xml", propria))])
    d = r.json()
    assert d["novos"] == [] and "próprio prestador" in d["ignorados"][0]["motivo"]


def test_nenhum_xml_valido(api):
    r = api.post("/api/clientes/importar-xmls", files=[("arquivos", ("a.xml", b"<outro/>"))])
    assert r.status_code == 400
    assert "Nenhuma NFS-e válida" in r.json()["mensagem"]
    assert "a.xml" in r.json()["detalhes"][0]


def _nota_exterior(base: bytes, nif: str | None = None, pais: str = "CA") -> bytes:
    doc = NFSeDoc.from_bytes(base)
    toma = doc.el("DPS/infDPS/toma")
    toma.clear()
    ns = "{http://www.sped.fazenda.gov.br/nfse}"

    def campo(parent, nome, valor):
        etree.SubElement(parent, ns + nome).text = valor

    campo(toma, "NIF" if nif else "cNaoNIF", nif or "2")
    campo(toma, "xNome", "CLIENTE EXTERIOR")
    end = etree.SubElement(toma, ns + "end")
    ext = etree.SubElement(end, ns + "endExt")
    for nome, valor in (("cPais", pais), ("cEndPost", "H0H 0H0"), ("xCidade", "Cidade Exemplo"), ("xEstProvReg", "ON")):
        campo(ext, nome, valor)
    for nome, valor in (
        ("xLgr", "Example Street"),
        ("nro", "100"),
        ("xCpl", "Floor 2"),
        ("xBairro", "Distrito Exemplo"),
    ):
        campo(end, nome, valor)
    return etree.tostring(doc.root)


def test_importar_exterior_sem_nif_preserva_endereco_e_edicoes(api, nfse_exemplo_bytes):
    xml = _nota_exterior(nfse_exemplo_bytes)
    r = api.post("/api/clientes/importar-xmls", files=[("arquivos", ("exterior.xml", xml))])
    assert r.status_code == 200, r.text
    dados = r.json()
    assert dados["ignorados"] == []
    c = dados["novos"][0]
    assert c["documento"].startswith("EXT")
    assert (c["nif"], c["c_nao_nif"], c["c_pais"]) == (None, "2", "CA")
    assert (c["c_end_post"], c["cidade"], c["estado"]) == ("H0H 0H0", "Cidade Exemplo", "ON")
    assert (c["logradouro"], c["numero"], c["complemento"], c["bairro"]) == (
        "Example Street",
        "100",
        "Floor 2",
        "Distrito Exemplo",
    )
    assert c["endereco_completo"] is True
    assert c["c_mun"] is None and c["cep"] is None
    assert api.get(f"/api/clientes/{c['documento']}").json() == c
    assert (
        api.put(
            f"/api/clientes/{c['documento']}", json={**c, "nome": "NOME EDITADO", "c_end_post": "H0H 0H1"}
        ).status_code
        == 200
    )
    outra = api.post("/api/clientes/importar-xmls", files=[("arquivos", ("mesmo.xml", xml))]).json()
    assert outra["novos"] == [] and outra["sem_alteracao"] == 1
    clientes = api.get("/api/clientes").json()
    assert len(clientes) == 1
    assert (clientes[0]["nome"], clientes[0]["c_end_post"]) == ("NOME EDITADO", "H0H 0H1")


def test_nif_nao_se_confunde_com_cnpj_ou_outro_pais(api, nfse_exemplo_bytes):
    doc = "11222333000181"
    assert api.put(f"/api/clientes/{doc}", json={"nome": "CLIENTE NACIONAL"}).status_code == 200
    r = api.post(
        "/api/clientes/importar-xmls",
        files=[
            ("arquivos", ("ca.xml", _nota_exterior(nfse_exemplo_bytes, doc, "CA"))),
            ("arquivos", ("us.xml", _nota_exterior(nfse_exemplo_bytes, doc, "US"))),
        ],
    )
    assert len(r.json()["novos"]) == 2
    clientes = api.get("/api/clientes").json()
    assert len(clientes) == 3 and len({c["documento"] for c in clientes}) == 3
    assert all(c["nif"] == doc for c in clientes if c["c_pais"])


def test_cadastro_exterior_criar_editar_buscar_e_excluir(api):
    dados = {
        "nome": "CLIENTE EXTERIOR",
        "c_pais": "CA",
        "nif": "AB-001",
        "c_end_post": "H0H 0H0",
        "cidade": "Cidade Exemplo",
        "estado": "ON",
        "logradouro": "Example Street",
        "numero": "10",
        "bairro": "Centro",
    }
    r = api.post("/api/clientes", json=dados)
    assert r.status_code == 200, r.text
    c = r.json()
    chave = c["documento"]
    assert api.post("/api/clientes", json=dados).status_code == 409
    assert api.get("/api/clientes", params={"q": "AB-001"}).json()[0]["documento"] == chave
    r = api.put(f"/api/clientes/{chave}", json={**dados, "nif": None, "c_nao_nif": "2"})
    assert r.status_code == 200 and r.json()["nif"] is None
    assert r.json()["documento"] == chave and r.json()["c_nao_nif"] == "2"
    assert api.delete(f"/api/clientes/{chave}").status_code == 200
    assert api.get(f"/api/clientes/{chave}").status_code == 404


@pytest.mark.parametrize(
    "campos",
    [
        {"c_pais": "BR", "c_nao_nif": "2"},
        {"c_pais": "XX", "c_nao_nif": "2"},
        {"c_pais": "CA"},
        {"c_pais": "CA", "c_nao_nif": "0"},
        {"c_pais": "CA", "nif": "ABC", "c_nao_nif": "2"},
    ],
)
def test_cadastro_exterior_rejeita_identificacao_invalida(api, campos):
    assert api.post("/api/clientes", json={"nome": "CLIENTE EXTERIOR", **campos}).status_code == 400


@pytest.mark.parametrize(
    "postal,cidade,estado",
    [
        ("AB 12-CD/3", "Cidade fora da lista IBGE", "Regiao livre"),
        ("00123", "東京", "地域"),
        ("POSTAL-EXTERIOR-LIVRE", "Cidade " * 12, "Provincia " * 8),
    ],
)
def test_cadastro_internacional_nao_aplica_regras_brasileiras_ao_endereco(api, postal, cidade, estado):
    dados = {
        "nome": "CLIENTE EXTERIOR",
        "c_pais": "JP",
        "nif": "AB/12-CD",
        "c_end_post": postal,
        "cidade": cidade.strip(),
        "estado": estado.strip(),
        "logradouro": "通り",
        "numero": "01-A",
        "complemento": "階",
        "bairro": "地区",
    }
    resposta = api.post("/api/clientes", json=dados)
    assert resposta.status_code == 200, resposta.text
    c = resposta.json()
    assert all(c[k] == v for k, v in dados.items())
    assert c["cep"] is None and c["c_mun"] is None
    dados["cidade"] = "Outra cidade livre"
    assert api.put(f"/api/clientes/{c['documento']}", json=dados).status_code == 200
    salvo = api.get(f"/api/clientes/{c['documento']}").json()
    assert all(salvo[k] == v for k, v in dados.items())


def test_listagem_reune_clientes_nacionais_e_internacionais(api):
    nacional = api.post("/api/clientes", json={"documento": "11222333000181", "nome": "CLIENTE NACIONAL"})
    internacional = api.post("/api/clientes", json={"nome": "CLIENTE EXTERIOR", "c_pais": "CA", "c_nao_nif": "2"})
    assert nacional.status_code == internacional.status_code == 200
    lista = api.get("/api/clientes", params={"pagina": 1}).json()
    assert lista["total"] == 2
    assert {c["c_pais"] for c in lista["itens"]} == {None, "CA"}


def test_cadastro_nacional_continua_validando_cnpj_cep_e_ibge(api):
    assert api.post("/api/clientes", json={"nome": "CLIENTE NACIONAL", "documento": "AB/12-CD"}).status_code == 400
    for campos in ({"cep": "AB 12-CD/3"}, {"c_mun": "Cidade fora da lista IBGE"}):
        resposta = api.post("/api/clientes", json={"nome": "CLIENTE NACIONAL", "documento": "11222333000181", **campos})
        assert resposta.status_code == 400


def test_onboarding_sem_nif_nao_usa_chave_interna_como_documento(api, nfse_exemplo_bytes):
    r = api.post("/api/onboarding/xmls", files=[("arquivos", ("exterior.xml", _nota_exterior(nfse_exemplo_bytes)))])
    assert r.status_code == 200, r.text
    linha = r.json()["linhas_sugeridas"][0]
    assert linha["documento"] == ""
    assert (linha["exterior"]["c_pais"], linha["exterior"]["c_nao_nif"]) == ("CA", "2")


def test_endereco_exterior_sobrevive_conversao_do_cadastro(nfse_exemplo_bytes):
    t = extrair_tomador(NFSeDoc.from_bytes(_nota_exterior(nfse_exemplo_bytes)))
    c = de_tomador(t)
    convertido = para_tomador(c, c.documento, c.nome)
    assert convertido.documento == "" and convertido.c_nao_nif == "2"
    assert convertido.exterior == t.exterior


@pytest.mark.parametrize("campo_valor", ["vServMoeda", "vFatura"])
def test_leitura_adn_preserva_tomador_sem_nif_e_valor_na_moeda(nfse_exemplo_bytes, campo_valor):
    doc = NFSeDoc.from_bytes(_nota_exterior(nfse_exemplo_bytes))
    ns = "{http://www.sped.fazenda.gov.br/nfse}"
    comercio = etree.SubElement(doc.el("DPS/infDPS/serv"), ns + "comExt")
    etree.SubElement(comercio, ns + campo_valor).text = "123.45"
    leitor = Leitor()
    leitor._documento(DocumentoDistribuido(1, doc.chave, "NFSE", None, etree.tostring(doc.root)), "11444777000161")
    linhas = leitor._linhas(leitor._notas, "")
    assert len(linhas) == 1
    assert linhas[0]["documento"] == ""
    exterior = linhas[0]["exterior"]
    assert (exterior["nif"], exterior["c_nao_nif"], exterior["c_pais"]) == ("", "2", "CA")
    assert exterior["c_end_post"] == "H0H 0H0" and exterior["v_serv_moeda"] == "123.45"
