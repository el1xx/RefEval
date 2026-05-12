export function buildMistakes(ref) {
  const issues = [];
  if (!ref.title || ref.title.length < 10) issues.push('Missing or very short title');
  if (!ref.authors || ref.authors.length === 0) issues.push('Missing authors');
  if (!ref.year) issues.push('Missing publication year');
  if (!ref.doi) issues.push('Missing DOI');
  if (!ref.journal && !ref.publisher) issues.push('Missing journal or publisher');
  if (ref.score?.letter_grade === 'D' || ref.score?.letter_grade === 'F')
    issues.push(`Low quality score: ${Math.round(ref.score?.total || 0)}/100`);
  return issues.length > 0 ? issues.join('; ') : 'No issues detected';
}

export function buildCorrections(ref) {
  const fixes = [];
  if (!ref.doi) fixes.push('Search for DOI on doi.org or the publisher website');
  if (!ref.authors || ref.authors.length === 0) fixes.push('Add author names');
  if (!ref.year) fixes.push('Add the publication year');
  if (!ref.journal && !ref.publisher) fixes.push('Add journal name or publisher');
  return fixes.length > 0 ? fixes.join('; ') : 'Reference looks complete';
}

export function mapBackendToForm(ref) {
  if (!ref) return null;
  if (ref.name !== undefined) return ref;

  const sjrQuartile = ref.score?.sjr_quartile;
  const qualityDetails = ref.score?.details?.quality || '';
  let sjr = 'N/A';
  if (sjrQuartile) {
    const detailMatch = qualityDetails.match(/SJR=([\d.]+), H=(\d+)/);
    sjr = detailMatch
      ? `${sjrQuartile} (SJR=${detailMatch[1]}, H-index=${detailMatch[2]})`
      : sjrQuartile;
  } else if (qualityDetails.includes('Not in SJR')) {
    sjr = 'Not in SJR';
  }

  return {
    id: ref.index,
    name: ref.title || '',
    author: Array.isArray(ref.authors) ? ref.authors.join(', ') : (ref.authors || ''),
    type: ref.journal ? 'Journal Article' : (ref.publisher ? 'Book' : 'Unknown'),
    year: ref.year || '',
    doi: ref.doi || '',
    journal: ref.journal || ref.publisher || '',
    quality: ref.score ? `${Math.round(ref.score.total)}/100 (${ref.score.letter_grade})` : 'N/A',
    sjr,
    completeness: ref.score
      ? `${Math.round(ref.score.completeness)}/100 — ${ref.score.details?.completeness || ''}`
      : 'N/A',
    recency: ref.score
      ? `${Math.round(ref.score.recency)}/100 — ${ref.score.details?.recency || ''}`
      : 'N/A',
    verification: ref.score
      ? `${Math.round(ref.score.verification)}/100 — ${ref.score.details?.verification || ''}`
      : 'N/A',
    mistakesToCorrect: buildMistakes(ref),
    howToCorrect: buildCorrections(ref),
  };
}