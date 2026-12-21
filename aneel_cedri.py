import pandas as pd
import requests

DOMINIO = "dadosabertos.aneel.gov.br"
CKAN_BASE = f"https://{DOMINIO}/api/3/action"
DATASET_ID = "indicadores-coletivos-de-continuidade-dec-e-fec"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
}


def obter_recursos(dataset_id):
    resp = requests.get(
        f"{CKAN_BASE}/package_show",
        params={"id": dataset_id},
        headers=HEADERS,
        timeout=30,
    )
    resp.raise_for_status()
    recursos = resp.json()["result"]["resources"]

    print("Todos os recursos do dataset:")
    for r in recursos:
        print(f" - Nome: '{r.get('name')}' | Formato: '{r.get('format')}' | ID: {r.get('id')} | Datastore: {r.get('datastore_active')}")

    # Seleciona todos os CSVs ativos no Datastore que não sejam de limite nem dicionário
    recursos_apurados = []
    for r in recursos:
        nome = r.get("name", "").lower()
        formato = r.get("format", "").upper()
        if formato == "CSV" and "limite" not in nome and "dominio" not in nome and "dicion" not in nome:
            recursos_apurados.append((r.get("name"), r["id"], r.get("url")))

    return recursos_apurados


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
        if not resp.ok:
            print(f"Aviso Datastore ({resp.status_code}): {resp.text[:200]}")
            break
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
    recursos = obter_recursos(DATASET_ID)
    if not recursos:
        print("Nenhum recurso CSV encontrado.")
        return

    lista_dfs = []
    for nome, res_id, url in recursos:
        print(f"Buscando CEDRI em: {nome}...")
        df_temp = buscar_dados_recurso(res_id, "CEDRI")
        if not df_temp.empty and "SigAgente" in df_temp.columns:
            df_temp = df_temp[df_temp["SigAgente"].astype(str).str.upper().str.contains("CEDRI", na=False)]
            if not df_temp.empty:
                print(f"  -> Encontrados {len(df_temp)} registros! Siglas de agente: {df_temp['SigAgente'].unique().tolist()}")
                lista_dfs.append(df_temp)

    if not lista_dfs:
        print("Nenhum registro com SigAgente contendo CEDRI foi encontrado.")
        return

    df_ap = pd.concat(lista_dfs, ignore_index=True)

    df_ap["Valor"] = df_ap["VlrIndiceEnviado"].astype(str).str.replace(",", ".").astype(float)
    df_ap["Ano"] = df_ap["AnoIndice"].astype(int)
    df_ap["Mes"] = df_ap["NumPeriodoIndice"].astype(int)
    df_ap = df_ap[df_ap["Ano"] >= 2020].copy()

    df_ap["Competencia"] = pd.to_datetime(
        df_ap["Ano"].astype(str) + "-" + df_ap["Mes"].astype(str).str.zfill(2) + "-01"
    )

    print("Indicadores encontrados:", df_ap["SigIndicador"].unique().tolist())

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

