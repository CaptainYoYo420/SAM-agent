import React from 'react'
import samLogoImg from '../assets/sam-logo.png'

export interface ThinkingLogoProps {
  isThinking?: boolean
  size?: number
  className?: string
  color?: string
}

export const ThinkingLogo: React.FC<ThinkingLogoProps> = ({
  isThinking = false,
  size = 18,
  className = '',
}) => {
  return (
    <div
      className={`relative inline-flex items-center justify-center flex-shrink-0 select-none ${className}`}
      style={{ width: size, height: size }}
    >
      {/* Pulsing Cyan-Blue-Violet Aura Glow while thinking */}
      {isThinking && (
        <span
          className="absolute inset-0 rounded-full bg-gradient-to-tr from-cyan-400/45 via-blue-500/35 to-violet-500/45 blur-[4px] animate-thinking-aura pointer-events-none"
          style={{ width: size * 1.35, height: size * 1.35 }}
        />
      )}

      <img
        src={samLogoImg}
        alt="SAM"
        width={size}
        height={size}
        draggable={false}
        className={`relative z-10 object-contain transition-transform duration-300 ${
          isThinking ? 'animate-thinking-spin' : ''
        }`}
        style={{ width: size, height: size }}
      />
    </div>
  )
}

export default ThinkingLogo
