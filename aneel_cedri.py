import pandas as pd
import requests

DOMINIO = "dadosabertos.aneel.gov.br"
CKAN_BASE = f"https://{DOMINIO}/api/3/action"
DATASET_ID = "indicadores-coletivos-de-continuidade-dec-e-fec"
CNPJ_CEDRI = "50105865000190"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
}


def obter_recursos_apurados(dataset_id):
    resp = requests.get(
        f"{CKAN_BASE}/package_show",
        params={"id": dataset_id},
        headers=HEADERS,
        timeout=30,
    )
    resp.raise_for_status()
    recursos = resp.json()["result"]["resources"]

    recursos_validos = []
    for r in recursos:
        nome = r.get("name", "")
        formato = r.get("format", "").upper()
        if formato == "CSV" and "limite" not in nome.lower() and "dominio" not in nome.lower():
            if any(str(ano) in nome for ano in range(2020, 2030)):
                recursos_validos.append((nome, r["id"]))

    print("Recursos encontrados:", [nome for nome, _ in recursos_validos])
    return recursos_validos


def buscar_dados_recurso(resource_id, termo_busca):
    registros = []
    offset = 0
    limit = 5000

    while True:
        resp = requests.get(
            f"{CKAN_BASE}/datastore_search",
            params={
                "resource_id": resource_id,
                "q": termo_busca,
                "limit": limit,
                "offset": offset,
            },
            headers=HEADERS,
            timeout=60,
        )
        resp.raise_for_status()
        resultado = resp.json()["result"]
        lote = resultado.get("records", [])
        if not lote:
            break
        registros.extend(lote)
        if len(lote) < limit:
            break
        offset += limit

    return pd.DataFrame(registros)


def main():
    recursos = obter_recursos_apurados(DATASET_ID)
    if not recursos:
        print("Nenhum recurso CSV encontrado.")
        return

    lista_dfs = []
    for nome, res_id in recursos:
        print(f"Consultando {nome}...")
        # Busca pelo CNPJ sem pontuação
        df_temp = buscar_dados_recurso(res_id, CNPJ_CEDRI)
        if df_temp.empty:
            # Fallback: busca por CEDRI caso o CNPJ esteja formatado
            df_temp = buscar_dados_recurso(res_id, "CEDRI")
        if not df_temp.empty:
            print(f"  -> {len(df_temp)} registros retornados em {nome}. SigAgente: {df_temp['SigAgente'].unique().tolist()}")
            lista_dfs.append(df_temp)

    if not lista_dfs:
        print("Nenhum dado encontrado nem por CNPJ nem por CEDRI.")
        return

    df_ap = pd.concat(lista_dfs, ignore_index=True)

    df_ap["Valor"] = df_ap["VlrIndiceEnviado"].astype(str).str.replace(",", ".").astype(float)
    df_ap["Ano"] = df_ap["AnoIndice"].astype(int)
    df_ap["Mes"] = df_ap["NumPeriodoIndice"].astype(int)
    df_ap["Competencia"] = pd.to_datetime(
        df_ap["Ano"].astype(str) + "-" + df_ap["Mes"].astype(str).str.zfill(2) + "-01"
    )

    print("Siglas encontradas:", df_ap["SigIndicador"].unique().tolist())

    df_ap = df_ap.drop_duplicates(subset=["IdeConjUndConsumidoras", "SigIndicador", "Competencia"])
    df_ap = df_ap.sort_values(["IdeConjUndConsumidoras", "SigIndicador", "Competencia"])

    df_ap["MediaMovel12M"] = (
        df_ap.groupby(["IdeConjUndConsumidoras", "SigIndicador"])["Valor"]
        .rolling(window=12, min_periods=12)
        .sum()
        .reset_index(level=[0, 1], drop=True)
    )

    limite_5_anos = df_ap["Competencia"].max() - pd.DateOffset(months=59)
    df_5anos = df_ap[df_ap["Competencia"] >= limite_5_anos].copy()
    df_5anos["Periodo"] = df_5anos["Competencia"].dt.strftime("%m/%Y")

    tabela_final = (
        df_5anos.pivot_table(
            index=["DscConjUndConsumidoras", "Competencia", "Periodo"],
            columns="SigIndicador",
            values="MediaMovel12M",
        )
        .reset_index()
        .sort_values(["DscConjUndConsumidoras", "Competencia"], ascending=[True, False])
        .drop(columns=["Competencia"])
        .round(2)
    )

    tabela_final.to_json(
        "indicadores_cedri.json", orient="records", force_ascii=False, indent=2
    )
    print(f"Sucesso! {len(tabela_final)} linhas salvas em indicadores_cedri.json")


if __name__ == "__main__":
    main()
