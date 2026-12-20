# Streamable HTTP MCP Verification Harness (`battle.training`)

A zero-dependency Python example showing how to validate a keyless Streamable HTTP MCP server (`https://api.battle.training/mcp`) inside TestZeus Hercules QA / agent workflows with a strict read-only tool allowlist.

## Run offline tests

```bash
python3 -m unittest discover -s examples/battle_training_mcp -p "test_*.py" -v
```

## Run live keyless MCP probe

```bash
python3 examples/battle_training_mcp/battle_training_mcp_harness.py --live --min-tools 21
```
