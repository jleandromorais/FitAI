"""O /docs descreve o que a API responde de verdade (bloco E do passo 5)."""


async def test_docs_page_and_schema_are_served(client):
    assert (await client.get("/docs")).status_code == 200
    assert (await client.get("/openapi.json")).status_code == 200


async def test_openapi_has_no_422_because_validation_is_400(client):
    schema = (await client.get("/openapi.json")).json()
    for path, ops in schema["paths"].items():
        for method, op in ops.items():
            assert "422" not in op["responses"], f"{method.upper()} {path} documenta 422"


async def test_generation_routes_are_documented(client):
    schema = (await client.get("/openapi.json")).json()
    post = schema["paths"]["/workout-generation-jobs"]["post"]
    get = schema["paths"]["/workout-generation-jobs/{job_id}"]["get"]
    assert post["tags"] == get["tags"] == ["workout-generation"]
    assert post["summary"] and post["description"] and get["summary"] and get["description"]
    assert set(post["responses"]) == {"202", "400", "401", "429"}
    assert set(get["responses"]) == {"200", "400", "401", "404"}
    components = schema["components"]["schemas"]
    assert components["WorkoutGenerationRequest"]["example"]["level"] == "Intermediário"
    assert components["WorkoutGenerationJobDto"]["example"]["status"] == "PENDING"
