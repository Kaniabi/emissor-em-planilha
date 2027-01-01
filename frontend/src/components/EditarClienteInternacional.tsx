import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Cliente } from "../api";
import { ErroCaixa, Gaveta, Spinner, useToast } from "../ui";
import { exteriorDoCliente, TomadorExterior } from "./TomadorExterior";

/** Cadastro internacional independente do formulário de CPF/CNPJ, CEP e município IBGE. */
export function EditarClienteInternacional({ inicial, fechar }: { inicial: Partial<Cliente>; fechar: () => void }) {
  const [dados, setDados] = useState(() => exteriorDoCliente(inicial));
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState<unknown>(null);
  const qc = useQueryClient();
  const toast = useToast();
  const novo = !inicial.documento;

  async function salvar(excluir = false) {
    setErro(null);
    setOcupado(true);
    try {
      if (excluir) await api.del(`/api/clientes/${inicial.documento}`);
      else if (novo) await api.post("/api/clientes", dados);
      else await api.put(`/api/clientes/${inicial.documento}`, dados);
      qc.invalidateQueries({ queryKey: ["clientes"] });
      toast(excluir ? "Cliente excluído do cadastro." : "Cliente internacional salvo.");
      fechar();
    } catch (e) {
      setErro(e);
    } finally {
      setOcupado(false);
    }
  }

  return (
    <Gaveta titulo={novo ? "Novo cliente internacional" : `Cliente internacional — ${inicial.nome}`} fechar={fechar}
      rodape={<>
        {!novo && <button className="btn btn--perigo" style={{ marginRight: "auto" }} disabled={ocupado} onClick={() => salvar(true)}>Excluir</button>}
        <button className="btn" onClick={fechar}>Cancelar</button>
        <button className="btn btn--primario" disabled={ocupado || !dados.nome.trim() || !dados.c_pais || (!dados.nif.trim() && !dados.c_nao_nif)} onClick={() => salvar()}>
          {ocupado && <Spinner />} Salvar cliente
        </button>
      </>}
    >
      <p>Identificação fiscal e endereço no exterior. Município, província e código postal são campos livres.</p>
      <div className="grade-form">
        <TomadorExterior cadastro valor={dados} onChange={setDados} />
        <label className="campo"><span>Telefone</span><input type="tel" value={dados.fone} onChange={(e) => setDados({ ...dados, fone: e.target.value })} /></label>
      </div>
      <ErroCaixa erro={erro} titulo="Não foi possível salvar o cliente internacional" />
    </Gaveta>
  );
}
