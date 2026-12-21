import { useEffect, useState } from 'react';
import PlaceArt from './PlaceArt';
import { fetchPlacePhoto, isLivePlaceId } from '../lib/photos';

// A photo slot that always looks finished. In order of preference: an explicit
// `src`, the place's real Google photo (with the photographer credit Google
// requires), and our own drawing for that kind of place (PlaceArt), which `hint`
// (the place's name, types or a Stop's words) helps to choose.
export default function PlacePhoto({ category = 'place', hint = '', src, placeId, alt = '', className = '', children }) {
  const wantsLive = !src && isLivePlaceId(placeId);
  // { placeId, photo } once the lookup for that place has answered
  const [live, setLive] = useState(null);
  // Remember which URLs failed, so a new URL gets a fresh attempt.
  const [failedUrls, setFailedUrls] = useState(() => new Set());
  const [loadedUrl, setLoadedUrl] = useState(null);

  useEffect(() => {
    if (!wantsLive) return undefined;
    let active = true;
    fetchPlacePhoto(placeId).then((photo) => {
      if (active) setLive({ placeId, photo });
    });
    return () => { active = false; };
  }, [wantsLive, placeId]);

  const liveAnswered = live?.placeId === placeId;
  const livePhoto = wantsLive && liveAnswered && live.photo?.url && !failedUrls.has(live.photo.url) ? live.photo : null;
  const url = (src && !failedUrls.has(src) ? src : null) || livePhoto?.url;

  return (
    <div className={`photo ${className}`}>
      <PlaceArt category={category} text={hint} />
      {url && (
        <img
          src={url}
          alt={alt}
          loading="lazy"
          decoding="async"
          data-loaded={loadedUrl === url ? 'true' : 'false'}
          onLoad={() => setLoadedUrl(url)}
          onError={() => setFailedUrls((prev) => new Set(prev).add(url))}
        />
      )}
      {children && <div className="photo__overlay">{children}</div>}
      {livePhoto?.attribution && url === livePhoto.url && (
        livePhoto.attribution_url ? (
          <a className="photo__credit" href={livePhoto.attribution_url} target="_blank" rel="noreferrer">
            Photo: {livePhoto.attribution}
          </a>
        ) : (
          <span className="photo__credit">Photo: {livePhoto.attribution}</span>
        )
      )}
    </div>
  );
}
