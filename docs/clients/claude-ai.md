# claude.ai (web and mobile)

The claude.ai web and mobile apps cannot start programs on your computer. They connect only to remote MCP servers over HTTPS. To use WHOOP MCP there, run it in hosted mode first.

## 1. Deploy hosted mode

Choose the connector settings that match your deployment. The [Render guide](../hosted-render.md) uses bearer mode (version 0.3.0 or later). The [original setup](../../README.md#hosted-mode-claudeai-web-and-mobile) uses a secret URL.

| Server setting | URL | Sign-in method |
|---|---|---|
| `MCP_AUTH_MODE=bearer` | `https://YOUR-HOST/mcp` | **API key** sent as **Authorization: Bearer** |
| `MCP_AUTH_MODE=path` (default, also the behavior in 0.2.1) | `https://YOUR-HOST/<MCP_SECRET>/mcp` | **No sign-in** |

Only one mode works at a time. Use a private connector for this single-account server. Anyone with access to a shared connector could read your data.

Anthropic's docs say the server must be reachable from the public internet on port 443. A URL with another port will not work.

## 2. Add a custom connector

On Pro and Max plans:

1. Go to **Customize** > **Connectors**.
2. Click **+ Add**, then **Add custom connector**.
3. Paste your full connector URL, including the path, and click **Continue**.
4. Check the name Claude filled in.
5. Under **Sign-in method**, use the table above. For **API key**, paste just `MCP_SECRET` and select **Authorization: Bearer** under **Send as**. Claude adds the prefix. WHOOP sign-in happens separately at `/auth`.
6. Click **Add**.

On Team and Enterprise plans, only Owners and Primary Owners can add a custom connector, under **Organization settings** > **Connectors** > **Add** > **Custom** > **Web**. Members then connect it from **Customize** > **Connectors**.

Free plans can add one custom connector.

## 3. Use it in a chat

Click **+** at the bottom left of the message box, choose **Connectors**, and turn on the WHOOP connector for that chat.

Anthropic's help center says custom connectors work across Claude clients, including the mobile apps. Its steps for adding one are for the web. It does not say whether you can add one from the mobile app.

## Protect your connector key

Keep the key and any URL containing it out of screenshots, logs and issues. If exposed, rotate `MCP_SECRET`, restart the server and update Claude. When switching from path to bearer mode, use a fresh key because old request logs may contain the previous one.

Only connect Claude to servers you trust. Here, that server is your own deployment.

Source: https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp (checked Dec 2026)
