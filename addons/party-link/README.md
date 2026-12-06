# Party link

Guests join your OpenSing party from anywhere, not only from your Wi-Fi. The TV shows an address on the internet, and
its QR code opens it.

It works through a small program (a Worker) on **your own** Cloudflare account. Your computer keeps one connection
open to it, and the Worker passes guests through that connection. Nobody connects into your home network and you open
no port on your router. A free Cloudflare account is enough for a party.

What it opens: while OpenSing is running with this add-on on, anyone who has the address and the party's code can join
as a guest. They can't reach admin or the host's controls. During a party, the **Party link** card on admin's Live tab
has **Wi-Fi only** and **Open to anywhere**.

## Set it up (five minutes, once)

You need a free [Cloudflare account](https://dash.cloudflare.com/sign-up) and a GitHub or GitLab account (Cloudflare
keeps a copy of the Worker's code there).

1. In OpenSing: the **Add-ons** tab, **Party link**, **Deploy with Cloudflare**. OpenSing makes a pass that only your
   computer and the Worker will know, puts it on your clipboard, and opens Cloudflare in your browser.

   The same page, if you are reading this somewhere else:
   [![Deploy to Cloudflare](https://deploy.workers.cloudflare.com/button)](https://deploy.workers.cloudflare.com/?url=https://github.com/a-streetcoder/OpenSing/tree/main/addons/party-link/worker)
2. At Cloudflare: sign in, choose your Git account, paste the pass where it asks for **HOST_SECRET**, and press
   **Deploy**. (The project name becomes the first part of the address; change it if you like.)
3. When it has deployed, open the Worker's address (Cloudflare shows a link to it, like
   `opensing-party.your-name.workers.dev`; the address is free). The page says the party isn't open, and under that:
   **Connect it to OpenSing on this computer**. Press it, on the computer OpenSing runs on. OpenSing checks that the
   Worker holds your pass and saves its address.

If that link can't reach OpenSing (another computer, or more than fifteen minutes later), open **Advanced** on the card, type the address in
**The Worker's address** and press **Save and check** instead.

From then on, when OpenSing starts, the TV shows that address and its QR code opens it.

### Without a GitHub account

1. Make an API token at [dash.cloudflare.com](https://dash.cloudflare.com/profile/api-tokens): **Create Token**, the
   template **Edit Cloudflare Workers**. Copy the token it shows.
2. On the Party link card, open **Advanced**, paste it in **Or, without GitHub: a Cloudflare API token** and press
   **Set it up with the token**. OpenSing puts the Worker on your account itself and fills in the address.

The token is used once and not kept: you can delete it at Cloudflare afterwards.

## Advanced: an address of your own

For `party.your-domain.com` instead of the `workers.dev` address. The domain must be on your Cloudflare account.

1. Set it up as above first.
2. At [dash.cloudflare.com](https://dash.cloudflare.com): **Workers & Pages**, the Worker (`opensing-party`), **Settings**, **Domains & Routes**, **Add**, **Custom domain**. Type the address you want, like
   `party.your-domain.com`. Cloudflare makes the DNS record and the certificate.
3. In OpenSing, on the Party link card, open **Advanced**, type that address in **The Worker's address**, leave the pass empty (the saved
   one is kept) and press **Save and check**.

## By hand, without a token

[worker/README.md](worker/README.md) deploys the same Worker with Cloudflare's `wrangler` tool. Then open **Advanced** on the card,
type its address and pass and press **Save and check**.

## Stop

**Turn off and forget** on the card forgets the address and the pass on this computer. To remove the Worker itself,
delete it at Cloudflare: **Workers & Pages**, the Worker, **Settings**, **Delete**.
