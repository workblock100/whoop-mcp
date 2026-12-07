# claude.ai (web and mobile)

The claude.ai web and mobile apps cannot start programs on your computer. They connect only to remote MCP servers over HTTPS. To use WHOOP MCP there, run it in hosted mode first.

## 1. Deploy hosted mode

Follow [Hosted mode](../../README.md#hosted-mode-claudeai-web-and-mobile) in the README. When you finish, you have a connector URL like `https://YOUR-HOST/<MCP_SECRET>/mcp`.

Anthropic's docs say the server must be reachable from the public internet on port 443. A URL with another port will not work.

## 2. Add a custom connector

On Pro and Max plans:

1. Go to **Customize** > **Connectors**.
2. Click **+ Add**, then **Add custom connector**.
3. Paste your full connector URL, including the path, and click **Continue**.
4. Check the name Claude filled in.
5. Under **Sign-in method**, choose **No sign-in**. Hosted mode has no OAuth sign-in for clients; the secret in the URL is what protects it.
6. Click **Add**.

On Team and Enterprise plans, only Owners and Primary Owners can add a custom connector, under **Organization settings** > **Connectors** > **Add** > **Custom** > **Web**. Members then connect it from **Customize** > **Connectors**.

Free plans can add one custom connector.

## 3. Use it in a chat

Click **+** at the bottom left of the message box, choose **Connectors**, and turn on the WHOOP connector for that chat.

Anthropic's help center says custom connectors work across Claude clients, including the mobile apps. Its steps for adding one are for the web. It does not say whether you can add one from the mobile app.

## Keep the URL secret

Anyone with the full URL can read the linked WHOOP account's data. Keep it out of screenshots, logs and issues. If it leaks, rotate `MCP_SECRET`, then remove the connector and add it again with the new URL.

Only connect Claude to servers you trust. Here, that server is your own deployment.

Source: https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp (checked Dec 2026)
