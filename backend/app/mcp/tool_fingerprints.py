# ruff: noqa: E501 -- public SHA-256 fingerprints carry explicit secret-scan annotations

EXPECTED_TOOL_FINGERPRINTS = {
    "regulatory.list_cases": "0cfba4a1136b54635a35872b63baec35e7f547ef8a673f71138afefb559e26db",  # pragma: allowlist secret
    "regulatory.get_case": "9364540f755c14f6b04e929413d1a9f4c99695ba9b35ef5cb8f67d49412df253",  # pragma: allowlist secret
    "context.get": "2e2b3cd3c0ca9ec67657ad8b2953dfd84c31454d1f0645c2216f9a24005a7bf5",  # pragma: allowlist secret
    "erp.read_report": (
        "9b6e9f442d900f841123ca36b41d30344a19c0e267929e09b1249331b9a8fd5f"  # pragma: allowlist secret
    ),
    "ops.list_failures": (
        "7a557c1fd6602406bf776272aeff6382833c8a6e768c82dc14907490ef60dbee"  # pragma: allowlist secret
    ),
    "tax.get_period_summary": (
        "109424ede1ba7e0d429a77b119ff2bd16104f002573648e37f32b4b9e6c940ef"  # pragma: allowlist secret
    ),
    "tax.process_received_reports": (
        "8542aea4708df053d0ee9d43bb0b99bafe9088f9b5fa992b268d9079aff4c806"  # pragma: allowlist secret
    ),
    "parties.search": "eaa06912c1ed4ce7bda1086bb3e18ff1eb526e27203d1e3bff928fdac0b357c7",  # pragma: allowlist secret
    "parties.create": "66912fd439261d0c521dcb397e05ea74dfc3bd8b9d764585a9acf8568c36f92a",  # pragma: allowlist secret
    "products.search": "4f101518151a3528dc23dffc726605b5bd8f37317907ce6ff32bebc89c27bd87",  # pragma: allowlist secret
    "products.create": "26994a3cf482d124a4d0642c2e1c7a5582bbcfabecf515bdb7565bdee1e82961",  # pragma: allowlist secret
    "leads.list": "345a04185847cf12dd155ab698e46a8f94538da9620429d1eabd3b38143ab170",  # pragma: allowlist secret
    "leads.activities": "43b07b77d43711cb5032d4e254390c3e1bd5de3cbb4d8f54661ef8a25d6faa63",  # pragma: allowlist secret
    "leads.create_with_party": (
        "e5e460e9a3250fb95c8a309e09efbfd52a6d0c8dbdaf0580dd9bb68a0cab218c"  # pragma: allowlist secret
    ),
    "leads.create_activity": (
        "bc7655270855e0c1b4444d5c11eb5a3bc9b1a7c41520e095a87f093b3eeb7ef8"  # pragma: allowlist secret
    ),
    "invoices.get": "ebfe2c0855f000ce67b3b032edaaf105f996ea62708e4bf725d736151de3ab93",  # pragma: allowlist secret
    "invoices.create_draft": (
        "f3bb8223f68e2cb147a392963a71c5ff24c8a1308a4ed5b158e8ec33ea26c69a"  # pragma: allowlist secret
    ),
    "invoices.email": "06810103589e5a22841c5c19a925692ab2b8c6a09fd19232cfaf9adcdd9608d6",  # pragma: allowlist secret
    "invoices.draft_options": "6050a6b0172456e3203d3cde9e8a3408845963947d7bafcb8cb12716b2b98fc5",  # pragma: allowlist secret
    "invoices.issue": "be890a3144a1697f0060411347128d938047382c3ae9fb66c435716c0817f2a7",  # pragma: allowlist secret
    "credit_notes.create_and_issue": (
        "5262d81451539c1d2c323df3ad2349de60b68c56e683a09f1a8338e8b3ec3dd0"  # pragma: allowlist secret
    ),
    "receivables.list": (
        "b7c11382a577a2f6d32c12c5d8435cb5bcf4c951ad2b618d90d2c3e718bfe2af"  # pragma: allowlist secret
    ),
    "receivables.record_payment": (
        "2edbcefd1d277d96e81214cfb39ec0ddb1e46c07e601ec5816d49bffb0bbfd4a"  # pragma: allowlist secret
    ),
    "receivables.send_reminder": (
        "7e39f766623d5c0036563e89582d457d350996c9f028b045dfe76155e2f0d6f6"  # pragma: allowlist secret
    ),
    "payables.list": "3a8cbe25d75289f2e3af8fb9d32b22417bf4ead5f8f39ec0f9dcbc8030c23ba1",  # pragma: allowlist secret
    "payables.create": "2701792bf8e04d95dbc3fd82ae18015b2e1a95c04336a9615d4e25f9b958b3ca",  # pragma: allowlist secret
    "payables.create_from_document": (
        "60bfa0cd7445562f1bf9581cda5e970ac3b2d8573f7863690774f380fd41c1c5"  # pragma: allowlist secret
    ),
    "payables.schedule_payment": (
        "30c2ea49b5a7d04b60f359fa277b2412773428fcf865e54c35ba4589c05413d9"  # pragma: allowlist secret
    ),
    "payables.record_payment": (
        "df32c627a25a716e827a2effcaab790944bec62888feec25c436b7c9cefdb2a6"  # pragma: allowlist secret
    ),
}
