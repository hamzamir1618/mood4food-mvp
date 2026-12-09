// The credit a photo's licence asks for (author, licence, source), when it asks for one.
// Inside a button a link isn't allowed, so there it's plain text.
export default function PhotoCredit({ credit, asText = false }) {
  if (!credit?.text) return null;
  if (asText) return <span className="photo-credit">{credit.text}</span>;
  return (
    <a className="photo-credit" href={credit.url} target="_blank" rel="noopener noreferrer">
      {credit.text}
    </a>
  );
}
