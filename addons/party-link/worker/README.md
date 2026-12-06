# Party link: the Worker

This is the public half of the Party link add-on for OpenSing. You deploy it **once**, on **your own** Cloudflare
account. After that the add-on connects to it by itself every time OpenSing starts, and guests anywhere can join
your party at the Worker's address.

What it does: your computer opens one connection out to this Worker and proves it is yours with a pass
(`HOST_SECRET`). The Worker then passes each guest's web requests and live connection through to OpenSing. Nobody
connects into your home network, and you open no port on your router.

What it opens: while OpenSing is running with the add-on on, **anyone on the internet who knows the address and the
party's code can join as a guest**. They cannot reach admin or the host's controls. When OpenSing is closed, the
address only says the party isn't open.

**The easy way is the Deploy to Cloudflare button** on the Party link card in OpenSing: [the guide](../README.md).
This page is the same by hand, with Cloudflare's `wrangler` tool.

## What you need

- A Cloudflare account (the free plan is enough for a party; see "Limits and cost").
- Node.js 20 or newer on any computer (it need not be the one OpenSing runs on).

## Deploy it (once)

1. Open a terminal in this `worker` folder.

2. Open `wrangler.jsonc`. You can change two things:
   - `name`: the Worker’s name (`opensing-party`). It becomes the address,
     `https://<name>.<your-subdomain>.workers.dev`. Pick something that isn't easy to guess, for example
     `sing-with-anna-7q4`.
   - `account_id`: only if your Cloudflare login has more than one account (the file says how).

3. Log in to Cloudflare (a browser window opens):

   ```
   npx wrangler login
   ```

4. Make a pass. This prints 64 random characters; copy them:

   ```
   node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"
   ```

5. Deploy:

   ```
   npx wrangler deploy
   ```

   It prints the Worker's address, like `https://sing-with-anna-7q4.anna.workers.dev`. Keep it.
   (The first time, Cloudflare may ask you to choose your `workers.dev` subdomain.)

6. Give the Worker the pass. Paste it when asked:

   ```
   npx wrangler secret put HOST_SECRET
   ```

   Until this is done, the Worker refuses every computer. A pass shorter than 24 characters is refused too.

7. In OpenSing on your computer: the Add-ons tab, the **Party link** card. Type the Worker's address and the same
   pass, and press **Save and check**. It tells you whether the Worker accepted the pass.

That's all. From now on, when OpenSing starts, the TV shows the Worker's address and its QR code opens it.
If the connection drops, the TV goes back to your Wi-Fi address until it is back.

## During the party

On admin's Live tab (also on your phone) the **Party link** card has two buttons: **Wi-Fi only** closes the link and
disconnects guests from outside; **Open to anywhere** opens it again.

## Change the pass, or stop

- New pass: run step 4 and step 6 again, then type the new pass on the Party link card. The old pass stops working
  for new connections at once (a computer already attached stays until it disconnects).
- Stop for good: `npx wrangler delete` in this folder, and press **Turn off and forget** on the card.

## Limits and cost

- One party per Worker. If a second computer attaches with the same pass, the first one is disconnected.
- A guest may send 1 MB in one request and 256 KB in one live message; 200 guests can be connected at once.
  These numbers are at the top of `worker.js`.
- Everything guests load travels from your computer through Cloudflare, so it is as fast as your home upload speed.
- Cost: the Worker uses one Durable Object. On Cloudflare's free plan, Workers and Durable Objects have daily
  allowances (requests, and the time the object is awake). A long party with many guests could reach them; Cloudflare
  then answers with errors until the next day (UTC) rather than charging you. On the paid plan ($5 a month at the
  time of writing) the allowances are far larger and use beyond them is billed. Check Cloudflare's pricing pages
  for Workers and Durable Objects before a big party.

## Try it without an account

`npx wrangler dev --var HOST_SECRET:<a pass of 24+ characters>` runs the Worker on this computer at
`http://127.0.0.1:8787`. (Stop OpenSing first, or add `--port 8799`, because OpenSing may use 8787 itself.)
The Party link card accepts `http://127.0.0.1:<port>` as an address for this.
