import { useOpcoes } from "./FiscalForm";
import type { Cliente } from "../api";

/** Tomador sem CNPJ/CPF, com endereço fora do Brasil. */
export interface DadosExterior {
  nif: string;
  /** Sem NIF: 1 dispensado, 2 não exigido. */
  c_nao_nif: string;
  nome: string;
  c_pais: string;
  c_end_post: string;
  cidade: string;
  estado: string;
  logradouro: string;
  numero: string;
  complemento: string;
  bairro: string;
  email: string;
  fone: string;
}

export const exteriorVazio: DadosExterior = {
  nif: "",
  c_nao_nif: "",
  nome: "",
  c_pais: "",
  c_end_post: "",
  cidade: "",
  estado: "",
  logradouro: "",
  numero: "",
  complemento: "",
  bairro: "",
  email: "",
  fone: "",
};

export function exteriorDoCliente(c: Partial<Cliente>): DadosExterior {
  const dados = { ...exteriorVazio };
  for (const campo of Object.keys(dados) as (keyof DadosExterior)[]) dados[campo] = c[campo] ?? "";
  return dados;
}

/** O que falta para a nota sair (o servidor confere de novo). */
export function faltaNoExterior(d: DadosExterior): string[] {
  const falta: string[] = [];
  if (!d.nif.trim() && !d.c_nao_nif) falta.push("NIF ou o motivo de não ter");
  if (!d.nome.trim()) falta.push("nome");
  if (!d.c_pais) falta.push("país");
  for (const [k, r] of [
    ["c_end_post", "código postal"],
    ["cidade", "cidade"],
    ["estado", "estado/província"],
    ["logradouro", "logradouro"],
    ["bairro", "bairro"],
  ] as const)
    if (!d[k].trim()) falta.push(r);
  return falta;
}

export function TomadorExterior({
  valor,
  onChange,
  cadastro = false,
}: {
  valor: DadosExterior;
  onChange: (d: DadosExterior) => void;
  cadastro?: boolean;
}) {
  const op = useOpcoes().data;
  const set = (k: keyof DadosExterior, v: string) =>
    onChange({ ...valor, [k]: v });
  const campo = (
    k: keyof DadosExterior,
    rotulo: string,
    extra?: { ajuda?: string; max?: number; largo?: boolean; tipo?: string; obrigatorio?: boolean },
  ) => (
    <label className={`campo${extra?.largo ? " largo" : ""}${extra?.obrigatorio ? " campo--obrigatorio" : ""}`}>
      <span>{rotulo}</span>
      <input
        type={extra?.tipo ?? "text"}
        value={valor[k]}
        maxLength={extra?.max}
        onChange={(e) => set(k, e.target.value)}
      />
      {extra?.ajuda && <small>{extra.ajuda}</small>}
    </label>
  );
  const semNif = !valor.nif.trim();
  return (
    <>
      <label className="campo campo--obrigatorio">
        <span>NIF</span>
        <input
          className="num"
          value={valor.nif}
          maxLength={40}
          onChange={(e) =>
            onChange({ ...valor, nif: e.target.value, c_nao_nif: "" })
          }
        />
        <small>Número de identificação fiscal do tomador no país dele.{semNif ? " Sem ele, diga ao lado por quê." : ""}</small>
      </label>
      {semNif ? (
        <label className="campo campo--obrigatorio">
          <span>Sem NIF, por quê?</span>
          <select
            value={valor.c_nao_nif}
            onChange={(e) => set("c_nao_nif", e.target.value)}
          >
            <option value="">Escolha</option>
            {op?.c_nao_nif?.map((o) => (
              <option key={o.valor} value={o.valor}>
                {o.descricao}
              </option>
            ))}
          </select>
          <small>Só quando o tomador não tem NIF.</small>
        </label>
      ) : (
        <span className="campo" aria-hidden="true" />
      )}
      {campo("nome", "Nome da empresa/pessoa", { max: 300, largo: true, obrigatorio: true })}
      <label className="campo campo--obrigatorio">
        <span>País</span>
        <select
          value={valor.c_pais}
          onChange={(e) => set("c_pais", e.target.value)}
        >
          <option value="">Escolha</option>
          {op?.paises?.filter((o) => o.valor !== "BR").map((o) => (
            <option key={o.valor} value={o.valor}>
              {o.descricao}
            </option>
          ))}
        </select>
      </label>
      {campo("c_end_post", "CEP / código postal", { max: cadastro ? undefined : 11, obrigatorio: !cadastro,
        ajuda: "Texto livre, incluindo letras, espaços e hífens. Sem consulta de CEP brasileiro." })}
      {campo("cidade", "Município / cidade", { max: cadastro ? undefined : 60, obrigatorio: !cadastro })}
      {campo("estado", "Estado, província ou região", { max: cadastro ? undefined : 60, obrigatorio: !cadastro })}
      {campo("logradouro", "Logradouro", { max: cadastro ? undefined : 255, largo: true, obrigatorio: !cadastro })}
      {campo("numero", "Número", { max: cadastro ? undefined : 60 })}
      {campo("complemento", "Complemento", { max: cadastro ? undefined : 156 })}
      {campo("bairro", "Bairro ou distrito", { max: cadastro ? undefined : 60, obrigatorio: !cadastro,
        ajuda: "Sem bairro, repita a cidade." })}
      {campo("email", "E-mail", { max: 80, tipo: "email" })}
    </>
  );
}
