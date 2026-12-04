from pathlib import Path

out = Path("/opt/mockbird_v2/")
svg = r'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 700" role="img" aria-labelledby="title desc">
  <title id="title">Mockbird</title>
  <desc id="desc">Marca vetorial Mockbird: pássaro estilizado construído com painéis de interface em azul e turquesa.</desc>
  <defs>
    <linearGradient id="teal" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#08DCCB"/>
      <stop offset="1" stop-color="#00AFAE"/>
    </linearGradient>
    <linearGradient id="blue" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#168BFF"/>
      <stop offset="1" stop-color="#0752C8"/>
    </linearGradient>
    <linearGradient id="wing" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#16CFC4"/>
      <stop offset="1" stop-color="#087DCE"/>
    </linearGradient>
  </defs>

  <!-- Upper interface panel -->
  <path d="M185 112
           Q185 76 224 86
           L422 135
           Q477 149 518 197
           L586 277
           Q553 246 504 236
           L226 180
           Q185 172 185 135 Z"
        fill="url(#teal)"/>
  <path d="M185 135 Q185 76 224 86 L422 135 Q477 149 518 197"
        fill="none" stroke="#49F2DF" stroke-width="7" stroke-linecap="round"/>
  <g fill="#F7FFFF">
    <circle cx="244" cy="132" r="11"/>
    <circle cx="278" cy="141" r="11"/>
    <circle cx="312" cy="149" r="11"/>
  </g>

  <!-- Middle interface panel -->
  <path d="M185 203
           Q185 174 218 181
           L480 235
           Q551 250 588 305
           Q610 338 592 371
           Q568 412 509 427
           L238 367
           Q185 355 185 311 Z"
        fill="url(#blue)"/>
  <path d="M185 203 Q185 174 218 181 L480 235"
        fill="none" stroke="#278FFF" stroke-width="6" stroke-linecap="round"/>
  <rect x="226" y="219" width="166" height="43" rx="12"
        transform="rotate(11 226 219)" fill="#8BD3FF" opacity=".95"/>

  <!-- Lower interface panel -->
  <path d="M205 318
           Q183 295 205 286
           L482 342
           Q521 350 532 378
           Q544 408 516 432
           L374 554
           Q338 582 297 568
           L232 545
           Q202 533 202 500 Z"
        fill="#0755C8"/>
  <path d="M205 318 Q183 295 205 286 L482 342"
        fill="none" stroke="#147DFF" stroke-width="6" stroke-linecap="round"/>

  <!-- Cursor -->
  <path d="M300 365 L353 405 L332 410 L350 439 L337 447 L319 418 L305 435 Z"
        fill="#FFFFFF" stroke="#FFFFFF" stroke-linejoin="round" stroke-width="5"/>

  <!-- Bird body / sweeping wing -->
  <path d="M566 173
           Q611 121 665 142
           Q704 157 728 196
           L786 226
           L713 259
           Q697 328 658 382
           Q619 436 548 475
           Q461 523 348 574
           Q441 493 489 437
           Q545 373 558 302
           Q566 253 566 173 Z"
        fill="#071B3D"/>
  <path d="M728 196 L786 226 L713 259 Z" fill="url(#teal)"/>
  <path d="M566 173
           Q611 121 665 142
           Q704 157 728 196
           Q693 253 657 300
           Q635 330 612 358
           Q638 300 631 252
           Q620 204 566 173 Z"
        fill="#071B3D"/>
  <circle cx="663" cy="203" r="12" fill="#FFFFFF"/>
  <path d="M548 475 Q461 523 348 574
           Q456 490 489 437
           Q529 389 548 336
           Q568 397 548 475 Z"
        fill="url(#wing)"/>

  <!-- Wordmark -->
  <g font-family="Inter, Avenir Next, Montserrat, Arial, sans-serif"
     font-size="88" font-weight="750" letter-spacing="-4">
    <text x="500" y="665" text-anchor="middle" fill="#071B3D">Mockbird</text>
  </g>
  <path d="M226 608 L226 663 L248 663 L248 635 L272 658 L296 635 L296 663 L318 663 L318 608 L272 650 Z"
        fill="url(#teal)" opacity=".0"/>
</svg>'''

icon_svg = r'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="150 65 660 540" role="img" aria-labelledby="title">
  <title id="title">Mockbird icon</title>
  <defs>
    <linearGradient id="teal" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#08DCCB"/><stop offset="1" stop-color="#00AFAE"/></linearGradient>
    <linearGradient id="blue" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#168BFF"/><stop offset="1" stop-color="#0752C8"/></linearGradient>
    <linearGradient id="wing" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#16CFC4"/><stop offset="1" stop-color="#087DCE"/></linearGradient>
  </defs>
  <path d="M185 112 Q185 76 224 86 L422 135 Q477 149 518 197 L586 277 Q553 246 504 236 L226 180 Q185 172 185 135 Z" fill="url(#teal)"/>
  <path d="M185 135 Q185 76 224 86 L422 135 Q477 149 518 197" fill="none" stroke="#49F2DF" stroke-width="7" stroke-linecap="round"/>
  <g fill="#F7FFFF"><circle cx="244" cy="132" r="11"/><circle cx="278" cy="141" r="11"/><circle cx="312" cy="149" r="11"/></g>
  <path d="M185 203 Q185 174 218 181 L480 235 Q551 250 588 305 Q610 338 592 371 Q568 412 509 427 L238 367 Q185 355 185 311 Z" fill="url(#blue)"/>
  <path d="M185 203 Q185 174 218 181 L480 235" fill="none" stroke="#278FFF" stroke-width="6" stroke-linecap="round"/>
  <rect x="226" y="219" width="166" height="43" rx="12" transform="rotate(11 226 219)" fill="#8BD3FF" opacity=".95"/>
  <path d="M205 318 Q183 295 205 286 L482 342 Q521 350 532 378 Q544 408 516 432 L374 554 Q338 582 297 568 L232 545 Q202 533 202 500 Z" fill="#0755C8"/>
  <path d="M205 318 Q183 295 205 286 L482 342" fill="none" stroke="#147DFF" stroke-width="6" stroke-linecap="round"/>
  <path d="M300 365 L353 405 L332 410 L350 439 L337 447 L319 418 L305 435 Z" fill="#FFFFFF" stroke="#FFFFFF" stroke-linejoin="round" stroke-width="5"/>
  <path d="M566 173 Q611 121 665 142 Q704 157 728 196 L786 226 L713 259 Q697 328 658 382 Q619 436 548 475 Q461 523 348 574 Q441 493 489 437 Q545 373 558 302 Q566 253 566 173 Z" fill="#071B3D"/>
  <path d="M728 196 L786 226 L713 259 Z" fill="url(#teal)"/>
  <path d="M566 173 Q611 121 665 142 Q704 157 728 196 Q693 253 657 300 Q635 330 612 358 Q638 300 631 252 Q620 204 566 173 Z" fill="#071B3D"/>
  <circle cx="663" cy="203" r="12" fill="#FFFFFF"/>
  <path d="M548 475 Q461 523 348 574 Q456 490 489 437 Q529 389 548 336 Q568 397 548 475 Z" fill="url(#wing)"/>
</svg>'''

(out / "mockbird-logo.svg").write_text(svg, encoding="utf-8")
(out / "mockbird-icon.svg").write_text(icon_svg, encoding="utf-8")
print("Arquivos SVG criados:")
print(out / "mockbird-logo.svg")
print(out / "mockbird-icon.svg")
