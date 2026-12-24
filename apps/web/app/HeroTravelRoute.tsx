export default function HeroTravelRoute() {
  const route = 'M48 238 C78 185 133 180 165 218 C196 255 254 244 273 201 C295 150 245 135 220 104 C189 66 220 39 258 49 C304 61 311 116 345 145 C376 171 413 161 433 125 C448 98 447 72 470 50';

  return (
    <svg className="hero-route" viewBox="0 0 520 290" aria-hidden="true" focusable="false">
      <defs>
        <path id="hero-route-path" d={route} />
        <filter id="road-shadow" x="-15%" y="-20%" width="130%" height="145%">
          <feDropShadow dx="0" dy="5" stdDeviation="5" floodColor="#123047" floodOpacity=".2" />
        </filter>
        <filter id="car-shadow" x="-40%" y="-60%" width="180%" height="220%">
          <feDropShadow dx="0" dy="3" stdDeviation="2" floodColor="#123047" floodOpacity=".35" />
        </filter>
        <linearGradient id="road-surface" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#315969" />
          <stop offset="1" stopColor="#244758" />
        </linearGradient>
        <linearGradient id="car-paint" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#FDB06A" />
          <stop offset="1" stopColor="#F47745" />
        </linearGradient>
      </defs>

      <circle className="route-sun" cx="408" cy="53" r="27" />
      <path className="route-land route-land-back" d="M34 73 Q90 15 146 57 T253 55 L253 91 Q180 65 116 106 T34 118Z" />
      <path className="route-land route-land-front" d="M286 222 Q345 179 402 215 T505 210 L505 269 Q440 242 379 272 T286 264Z" />
      <path className="road-edge" d={route} filter="url(#road-shadow)" />
      <path className="road-surface" d={route} />
      <path className="road-centerline" d={route} />

      <circle className="route-origin-halo" cx="48" cy="238" r="13" />
      <circle className="route-origin" cx="48" cy="238" r="6" />
      <g className="route-pin" transform="translate(470 50)">
        <path d="M0 17 C-3 11-13 2-13-5 A13 13 0 1 1 13-5 C13 2 3 11 0 17Z" />
        <circle cx="0" cy="-5" r="4.2" />
      </g>

      <g className="hero-car" filter="url(#car-shadow)">
        <rect className="car-tire" x="-12" y="-10" width="7" height="4" rx="1.8" />
        <rect className="car-tire" x="6" y="-10" width="7" height="4" rx="1.8" />
        <rect className="car-tire" x="-12" y="6" width="7" height="4" rx="1.8" />
        <rect className="car-tire" x="6" y="6" width="7" height="4" rx="1.8" />
        <path className="car-body" d="M-13-8 Q-12-11-8-11 H7 Q11-10 13-6 L15-2 V5 L12 9 H-11 L-14 5 V-3Z" />
        <path className="car-window" d="M-8-8 H6 Q9-7 10-3 V-1 H-9 V-5Q-9-7-8-8Z" />
        <path className="car-window car-rear-window" d="M-9 1 H10 V4 Q9 6 7 6 H-7 Q-9 5-9 3Z" />
        <path className="car-hood" d="M-10-2 H11 V0 H-10Z" />
        <path className="car-lights" d="M-11-7l-2 1v2h3zm22 0 2 1v2h-3z" />
        <animateMotion dur="12s" repeatCount="indefinite" rotate="auto" calcMode="spline" keyPoints="0;1;0" keyTimes="0;0.5;1" keySplines=".42 0 .58 1;.42 0 .58 1">
          <mpath href="#hero-route-path" />
        </animateMotion>
      </g>
    </svg>
  );
}
