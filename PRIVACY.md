# Privacy and data protection

OpenGovMail is open-source email and instant messaging software that organizations install and run on their own servers. This statement explains who is responsible for personal data in an OpenGovMail deployment, what personal data the software handles, and the features that help the organization running it protect that data and comply with the law.

OpenGovMail is developed and maintained by the [Lanka Software Foundation](https://opensource.lk) (LSF), a non-profit organization registered in Sri Lanka.

## Who is responsible for your data

Each OpenGovMail deployment is installed and operated by an organization, usually a government institution. That organization decides who gets an account, what is stored and for how long, and where the servers run. Under data protection law it is the data controller for the deployment.

The OpenGovMail maintainers:

- don't host or operate any deployment
- have no accounts on deployments and can't read their data
- receive no usage data: OpenGovMail's own services don't send telemetry or analytics to the project or to any third party

If you have an account on an OpenGovMail deployment and want to know how your data is used, or want to exercise your rights over it, contact the organization that runs it.

## Personal data the software handles

A deployment can collect, store and send the following personal data:

- Account data: name, email address, username, an invitation email address used to set up the account, organization unit, groups and role.
- Authentication data: password hashes, multi-factor authentication settings, and sign-in records, including IP addresses, in service logs.
- Content users create: email messages and attachments, instant messages, calendars, contacts and files. This content can contain any kind of personal data.

OpenGovMail collects this data only to provide email, instant messaging and collaboration services to the organization's users. It doesn't use it for advertising, profiling or any other purpose.

## How OpenGovMail protects personal data

### Data stays with the organization

Every service (mail, instant messaging, storage, identity and collaboration) runs on the organization's own infrastructure, in one deployment. Messages between users of the same deployment never pass through an outside service.

### One identity, managed in one place

Every account lives in a single identity server (ThunderID). Mail, instant messaging, calendars and files all check sign-in against it, so an administrator adds, changes or removes a user once. Only administrators can create accounts; there is no public sign-up.

### Sign-in controls

Sign-in supports multi-factor authentication, which administrators can make mandatory. It also supports password policies, protection against repeated failed sign-ins and restriction by IP address. Administrators get role-based access.

### Encryption in transit

TLS certificates are issued automatically for every hostname. Mail is sent with STARTTLS, mail apps connect over TLS, and every web service uses HTTPS. Instant messages are end-to-end encrypted.

### Separation of data

Each user's mailbox is stored in its own database, and attachments are kept in object storage, separate from mailboxes. Network policies limit which internal services can reach each other.

### Protection against impersonation and threats

SPF, DKIM and DMARC protect the organization's domains from spoofing. Incoming and outgoing mail can be scanned for spam, phishing and malware.

### Secure development

Every change is scanned for known vulnerabilities, and security problems can be reported privately under our [security policy](SECURITY.md).

### Backups and retention

Configurable backups and retention policies for email are planned. Until they are released, the organization sets up backups and retention on its own infrastructure. See the [feature list](docs/FEATURE_LIST.md) for current status.

## Supporting people's rights over their data

OpenGovMail gives the organization the tools it needs to respond when someone asks to see, correct or export their personal data:

- Access and export: a user's mail can be exported with any standard mail app (IMAP), and calendars and contacts can be synced to any app that supports CalDAV and CardDAV.
- Correction: account details are changed once, in the identity server.
- Data minimization: OpenGovMail asks for only the account details needed to provide the service.

## Personal data LSF itself handles

When you take part in the project, LSF receives only what you choose to share:

- GitHub: issues, pull requests and comments are public and governed by [GitHub's privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).
- Reports to <security@opensource.lk>: we use your name, email address and report only to investigate and fix the problem, keep them confidential, and credit you only if you agree.
- Matrix: messages in the project's Matrix room are stored on LSF's Matrix server at mail.opensource.lk and are visible to everyone in the room.

## Contact and changes

For questions about this statement, email <contact@opensource.lk>. We'll update this statement when OpenGovMail changes in ways that affect personal data; the history of every change is visible in this repository.

Last updated: November 30, 2026.
