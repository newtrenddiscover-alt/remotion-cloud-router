import React from 'react';
import {AbsoluteFill, Composition, interpolate, registerRoot, useCurrentFrame, useVideoConfig} from 'remotion';

// Three seconds, 4K, 30 fps. Written in 1920x1080 units and scaled up. The four bars are fixed colours for checking the output.
const BARS = ['#FF0000', '#00FF00', '#0000FF', '#808080'];
const Main = ({title = 'Drawn on a rented GPU'}) => {
	const frame = useCurrentFrame();
	const {durationInFrames, width} = useVideoConfig();
	const p = interpolate(frame, [0, 24], [0, 1], {extrapolateRight: 'clamp'});
	return (
		<AbsoluteFill style={{background: '#0E1117'}}>
			<div style={{position: 'absolute', width: 1920, height: 1080, transformOrigin: '0 0', transform: `scale(${width / 1920})`, fontFamily: 'sans-serif', color: '#fff'}}>
				<div style={{position: 'absolute', left: 1180, top: 190, width: 520, height: 520, borderRadius: 90, background: 'linear-gradient(135deg, #43E7E6, #1D3FE0)', transform: `perspective(1400px) rotateY(${frame * 4}deg) rotateX(18deg)`, filter: 'drop-shadow(0 50px 70px rgba(67,231,230,.35))'}} />
				<div style={{position: 'absolute', left: 130, top: 330, width: 980, fontSize: 130, lineHeight: 1.08, fontWeight: 800, opacity: p, transform: `translateX(${(p - 1) * 90}px)`}}>{title}</div>
				<div style={{position: 'absolute', left: 130, top: 690, fontSize: 56, color: '#93A1B5', fontVariantNumeric: 'tabular-nums'}}>frame {frame + 1} / {durationInFrames}</div>
				<div style={{position: 'absolute', left: 0, bottom: 0, display: 'flex'}}>{BARS.map((c) => <div key={c} style={{width: 480, height: 130, background: c}} />)}</div>
			</div>
		</AbsoluteFill>
	);
};

registerRoot(() => <Composition id="Main" component={Main} width={3840} height={2160} fps={30} durationInFrames={90} defaultProps={{}} />);
