<!-- This page is SECURITY.md from the repository root, included when the site is built (scripts/docs_hooks.py), followed by the section below. -->
<!-- include: SECURITY.md -->

## Verifying a release

For each version tag, the release workflows sign a build provenance attestation with GitHub's
[artifact attestations](https://docs.github.com/en/actions/security-guides/using-artifact-attestations-to-establish-provenance-for-builds)
for the wheel, the sdist, the SBOM and the Docker image. It ties the file's or image's digest to
this repository, the tag and the workflow that built it. Check one with the
[GitHub CLI](https://cli.github.com/), using your version in place of 0.2.0:

```bash
# The wheel (the same command checks the sdist, mcp_whoop-0.2.0.tar.gz)
python -m pip download mcp-whoop==0.2.0 --no-deps --dest .
gh attestation verify mcp_whoop-0.2.0-py3-none-any.whl \
  --repo workblock100/whoop-mcp \
  --signer-workflow workblock100/whoop-mcp/.github/workflows/release.yml \
  --source-ref refs/tags/v0.2.0

# The CycloneDX SBOM attached to the GitHub Release
gh release download v0.2.0 --repo workblock100/whoop-mcp --pattern '*.cdx.json'
gh attestation verify mcp-whoop-0.2.0.cdx.json \
  --repo workblock100/whoop-mcp \
  --signer-workflow workblock100/whoop-mcp/.github/workflows/release.yml \
  --source-ref refs/tags/v0.2.0

# The Docker image (gh reads its digest from ghcr.io, so run docker login ghcr.io first)
gh attestation verify oci://ghcr.io/workblock100/whoop-mcp:0.2.0 \
  --repo workblock100/whoop-mcp \
  --signer-workflow workblock100/whoop-mcp/.github/workflows/docker-publish.yml \
  --source-ref refs/tags/v0.2.0
```

Verification fails if the file or image was changed, or wasn't built by that workflow from that
tag. PyPI also keeps a [PEP 740](https://peps.python.org/pep-0740/) attestation for each file,
made when the release workflow uploads it with Trusted Publishing.
