# Alexa for the lights, the AWS way

**Not in use.** The lights answer an Echo directly, with no accounts: see
"Alexa" in `README.md`. These steps are only for if that stops working. They
need AWS's paid plan with advanced features, which cannot be undone: the free
plan is fixed to Stockholm, and Alexa in English (UK) needs Ireland.

About 45 minutes, once. You need the Amazon login your Echos use, and a bank
card for AWS. The skill stays private to your account: it is never published.

Amazon is renaming "skills" to "add-ons", so some buttons may say that instead.

## 1. Amazon developer account (free)

1. Go to https://developer.amazon.com and sign in **with the login your Echos
   use**. Fill in the form if it asks.

## 2. A sign-in page for the skill

Alexa insists that a lights skill has a sign-in, so we use Amazon's own.

1. At https://developer.amazon.com/loginwithamazon/console/site/lwa/overview.html
   choose **Create a New Security Profile**.
2. Name: `X-mass Lights`. Description: anything. Privacy address: any page of
   yours, such as `https://corteil.github.io/lights-location/`. Save.
3. Choose **Show Client ID and Client Secret** and keep the page open. The
   secret is a password: do not send it to anyone, Claude included.

## 3. The skill

1. At https://developer.amazon.com/alexa/console/ask choose **Create Skill**.
2. Name `X-mass Lights`, main language **English (UK)**, type **Smart Home**,
   then **Provision your own**.
3. Payload version **v3**. Copy **Your Skill ID** (`amzn1.ask.skill....`).

## 4. AWS account

1. Go to https://aws.amazon.com and create an account. Upgrade it to
   the paid plan and activate advanced features, to be able to use Ireland. For seven boards the cost should be pennies a month at most.
2. Search for **Budgets**, **Create budget**, **Zero spend budget**, and give
   your email. It tells you if anything is ever charged.

## 5. Run the script

1. In AWS, top right, choose the region **Europe (Ireland) eu-west-1**.
2. Open **CloudShell** (the `>_` at the top). Wait for the prompt.
3. **Actions, Upload file**: `alexa/private/aws_setup.py` from this project.
4. Type this with your skill ID:

       python3 aws_setup.py amzn1.ask.skill.....

5. It ends with a line starting `arn:aws:lambda`. Copy it.
6. **Actions, Download file**: `lights-alexa.json`. Put it on the Pi.

## 6. Join them up

1. In the skill, paste the `arn:aws:lambda...` line as the **Default endpoint**,
   tick **Europe, India**, paste it there too, and save.
2. Open **Account linking** and fill in:

   | | |
   |---|---|
   | Authorization type | Auth code grant |
   | Web authorization URI | `https://www.amazon.com/ap/oa` |
   | Access token URI | `https://api.amazon.com/auth/o2/token` |
   | Client ID and secret | from step 2 |
   | Authentication scheme | HTTP Basic |
   | Scope | `profile:user_id` |

3. Copy the **Alexa redirect URLs** shown there (three of them). Back on the
   security profile from step 2: **Web Settings, Edit, Allowed Return URLs**,
   add all three, save. Then save the account linking page.

## 7. The boards

With the server board on the Pi's USB:

    python3 tools/alexa_setup.py install lights-alexa.json 3fa92c

Add the ends of other 2350 W IDs to the same line if they might take over as
server. On the lights page, select the server: **About this board** should say
`Alexa: connected`.

## 8. Use it

1. In the Alexa app: **More, Skills & Games, Your Skills, Dev**, then X-mass
   Lights, **Enable**, and sign in.
2. "Alexa, discover devices."

Then try:

- "Alexa, turn on Christmas lights" (all of them)
- "Alexa, set Dots to 40 percent"
- "Alexa, set Dots to blue"
- "Alexa, set Dots pattern to candy cane"

Names are the ones on the lights page, groups included. After adding or renaming
a board or group, say "Alexa, discover devices" again. If Alexa has another
device with the same name, rename one of them.

## If it does not work

- **About this board** says `no link`: the reason is next to it.
- The skill finds nothing: the server must say `connected` first.
- Anything else: in AWS, **CloudWatch, Log groups, /aws/lambda/xmas-lights**.
